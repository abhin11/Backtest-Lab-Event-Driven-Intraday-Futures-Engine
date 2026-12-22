using System;
using System.Collections.Generic;
using System.ComponentModel.DataAnnotations;
using NinjaTrader.Cbi;
using NinjaTrader.Data;
using NinjaTrader.NinjaScript;

namespace NinjaTrader.NinjaScript.Strategies
{
    public class BacktestLabOrbVwap : Strategy
    {
        private System.TimeZoneInfo eastern;
        private System.TimeZoneInfo applicationTimeZone;
        private readonly List<double> orHistory = new List<double>();
        private readonly List<double> completedEmaHistory = new List<double>();
        private DateTime sessionDate, breakoutTime;
        private DateTime emaBinStart;
        private double orHigh, orLow, cumulativePv, cumulativeVolume;
        private double emaBinClose, completedEma;
        private double pendingEntryStop;
        private double entryFillValue;
        private double dayStartProfit, peakEquity;
        private int openingBars, entriesToday, phase, breakoutSide;
        private int entrySumFilled, entryRequestedQuantity;
        private int emaSampleCount;
        private int observedTrades, consecutiveLossesToday;
        private Order entryOrder, stopOrder, targetOrder;
        private bool entryCounted;
        private DateTime lastMinuteClose, entryTimeEt;
        private int fiveMinuteCount, atrSamples, speedState;
        private double fiveOpen, fiveHigh, fiveLow, fiveClose, previousFiveClose, atrFive;
        private double signalOpen, signalHigh, signalLow, signalClose;
        private double initialStop, originalTarget, managedStop, bestHigh, bestLow;
        private bool breakevenActive, breakevenTriggered, breakevenExitSubmitted, trailingActive, slowExitSubmitted;
        private double managedTradeProfit;
        private bool managedTradeSeen;

        protected override void OnStateChange()
        {
            if (State == State.SetDefaults)
            {
                Name = "BacktestLabOrbVwap";
                Description = "Port of the saved Backtest Lab ORB VWAP experiment.";
                Calculate = Calculate.OnBarClose;
                EntriesPerDirection = 1;
                EntryHandling = EntryHandling.AllEntries;
                IsExitOnSessionCloseStrategy = false;
                StartBehavior = StartBehavior.WaitUntilFlat;
                RealtimeErrorHandling = RealtimeErrorHandling.StopCancelClose;
                IncludeTradeHistoryInBacktest = true;
                BarsRequiredToTrade = 60;
                DaysToLoad = 45;

                OpeningRangeMinutes = 30; SessionStart = 93000; SessionEnd = 160000;
                EntryCutoff = 153000; ForceFlatTime = 155500;
                EmaPeriod = 50; EmaSlopeBars = 4; OrLookbackSessions = 20;
                MinOrPercentile = 0.20; MaxOrPercentile = 0.95;
                BreakoutBufferTicks = 1; RetestToleranceTicks = 1;
                BreakoutExpiryMinutes = 45; StopBufferTicks = 1; MinStopTicks = 4;
                RiskRewardMultiple = 2.5; MaxEntriesPerDay = 2;
                UseFixedPointStopLoss = true; FixedStopLossPoints = 7.0;
                TradeLong = true; TradeShort = true;
                UseAdaptiveOrFilter = true; UseVwapFilter = true; UseEmaFilter = true;
                UseEmaSlopeFilter = false; UseBreakoutBufferFilter = true;
                UseRetestFilter = true; UseDirectionalRetestCloseFilter = true;
                UseBreakoutExpiryFilter = true; UseMidpointInvalidationFilter = true;
                // The saved Backtest Lab run used three contracts on its widest stop
                // ($258.75 total risk), so keep the ceiling above that amount.
                Quantity = 3; MaxRiskDollars = 250; DailyLossLimit = 250;
                MaxDrawdown = 5000; MaxConsecutiveLossesPerDay = 1;
                SignalTimeframeMinutes = 1;
                UseBreakeven = false; BreakevenTriggerMode = "target_fraction";
                BreakevenTriggerValue = 0.5;
                UseSpeedExit = false; SpeedMilestoneMode = "points";
                SpeedMilestoneValue = 15; SpeedWindowMinutes = 30; SlowExitFraction = 0.5;
                UseTrailingStop = false; TrailingActivationR = 2;
                TrailingAtrPeriod = 14; TrailingAtrMultiple = 2;
                RunnerExitMode = "target_or_trail";
            }
            else if (State == State.DataLoaded)
            {
                if (BarsPeriod.BarsPeriodType != BarsPeriodType.Minute || BarsPeriod.Value != 1)
                    throw new InvalidOperationException("BacktestLabOrbVwap requires a 1-minute primary data series.");

                eastern = System.TimeZoneInfo.FindSystemTimeZoneById("Eastern Standard Time");
                applicationTimeZone = Core.Globals.GeneralOptions.TimeZoneInfo;
                sessionDate = DateTime.MinValue;
                emaBinStart = DateTime.MinValue;
                orHigh = double.MinValue; orLow = double.MaxValue;
                observedTrades = 0; peakEquity = 0;
                emaSampleCount = 0; completedEma = double.NaN;
                completedEmaHistory.Clear();
                pendingEntryStop = double.NaN;
                lastMinuteClose = DateTime.MinValue;
                previousFiveClose = double.NaN; atrFive = double.NaN;
                fiveMinuteCount = atrSamples = 0;
                if (SignalTimeframeMinutes != 1 && SignalTimeframeMinutes != 5)
                    throw new InvalidOperationException("Signal timeframe must be 1 or 5 minutes.");
                if ((BreakevenTriggerMode != "target_fraction" && BreakevenTriggerMode != "initial_r")
                    || (SpeedMilestoneMode != "points" && SpeedMilestoneMode != "initial_r")
                    || (RunnerExitMode != "target_or_trail" && RunnerExitMode != "trail_only"))
                    throw new InvalidOperationException("Invalid optional ORB control mode.");
                ResetEntryTracking();
            }
        }

        protected override void OnBarUpdate()
        {
            if (BarsInProgress != 0 || CurrentBars[0] < 1) return;
            DateTime et = EasternTime(Time[0]);
            UpdateCompletedEma(et, Close[0]);
            bool fiveMinuteClosed = UpdateFiveMinuteBar(et);
            if (sessionDate != et.Date) ResetSession(et.Date);
            UpdateCompletedTrades();

            int clock = ToTime(et);
            if (clock >= ForceFlatTime)
            {
                CancelWorkingEntry();
                if (Position.MarketPosition == MarketPosition.Long) ExitLong("TimeExit", "OrbLong");
                else if (Position.MarketPosition == MarketPosition.Short) ExitShort("TimeExit", "OrbShort");
                return;
            }

            // NinjaTrader stamps a minute bar with its closing time. Therefore,
            // the 09:30-16:00 ET session is represented by bars stamped
            // 09:31 through 16:00, and the 09:30-10:00 opening range by bars
            // stamped 09:31 through 10:00.
            DateTime start = et.Date.AddHours(SessionStart / 10000).AddMinutes((SessionStart / 100) % 100);
            DateTime end = et.Date.AddHours(SessionEnd / 10000).AddMinutes((SessionEnd / 100) % 100);
            if (et <= start || et > end) return;

            double typical = (High[0] + Low[0] + Close[0]) / 3.0;
            cumulativePv += typical * Volume[0]; cumulativeVolume += Volume[0];
            double vwap = cumulativeVolume > 0 ? cumulativePv / cumulativeVolume : double.NaN;
            if (et <= start.AddMinutes(OpeningRangeMinutes))
            {
                orHigh = Math.Max(orHigh, High[0]); orLow = Math.Min(orLow, Low[0]); openingBars++; return;
            }

            if (phase == 0) FinalizeOpeningRange();
            if (Position.MarketPosition != MarketPosition.Flat) UpdateManagedPosition(et);
            if (SignalTimeframeMinutes == 5 && !fiveMinuteClosed) return;
            if (emaSampleCount < EmaPeriod || completedEmaHistory.Count <= EmaSlopeBars) return;
            double equity = CurrentEquity(); peakEquity = Math.Max(peakEquity, equity);
            if (phase == 9 || clock >= EntryCutoff || entriesToday >= MaxEntriesPerDay
                || Position.MarketPosition != MarketPosition.Flat || RiskHalted(equity)) return;

            double ema = completedEma;
            int lastEma = completedEmaHistory.Count - 1;
            double emaSlope = completedEmaHistory[lastEma] - completedEmaHistory[lastEma - EmaSlopeBars];
            bool longBias = (!UseVwapFilter || signalClose > vwap) && (!UseEmaFilter || signalClose > ema) && (!UseEmaSlopeFilter || emaSlope > 0);
            bool shortBias = (!UseVwapFilter || signalClose < vwap) && (!UseEmaFilter || signalClose < ema) && (!UseEmaSlopeFilter || emaSlope < 0);
            double midpoint = (orHigh + orLow) / 2.0;

            if (phase == 1)
            {
                double buffer = UseBreakoutBufferFilter ? BreakoutBufferTicks * TickSize : 0;
                if (TradeLong && longBias && signalClose >= orHigh + buffer)
                {
                    if (UseRetestFilter) StartRetest(1, et);
                    else SubmitEntry(true, Math.Min(FloorToTick(midpoint), signalClose - MinStopTicks * TickSize));
                }
                else if (TradeShort && shortBias && signalClose <= orLow - buffer)
                {
                    if (UseRetestFilter) StartRetest(-1, et);
                    else SubmitEntry(false, Math.Max(CeilToTick(midpoint), signalClose + MinStopTicks * TickSize));
                }
                return;
            }

            if (phase != 2) return;
            if ((UseBreakoutExpiryFilter && (et - breakoutTime).TotalMinutes > BreakoutExpiryMinutes)
                || (breakoutSide == 1 && (!longBias || (UseMidpointInvalidationFilter && signalClose < midpoint)))
                || (breakoutSide == -1 && (!shortBias || (UseMidpointInvalidationFilter && signalClose > midpoint))))
            { ResetBreakout(); return; }

            double tolerance = RetestToleranceTicks * TickSize;
            if (breakoutSide == 1)
            {
                bool touched = signalLow <= orHigh + tolerance;
                bool confirmed = signalClose > orHigh && (!UseDirectionalRetestCloseFilter || signalClose > signalOpen);
                if (touched && confirmed)
                    SubmitEntry(true, Math.Min(FloorToTick(Math.Max(midpoint, signalLow - StopBufferTicks * TickSize)), signalClose - MinStopTicks * TickSize));
            }
            else
            {
                bool touched = signalHigh >= orLow - tolerance;
                bool confirmed = signalClose < orLow && (!UseDirectionalRetestCloseFilter || signalClose < signalOpen);
                if (touched && confirmed)
                    SubmitEntry(false, Math.Max(CeilToTick(Math.Min(midpoint, signalHigh + StopBufferTicks * TickSize)), signalClose + MinStopTicks * TickSize));
            }
        }

        private void FinalizeOpeningRange()
        {
            phase = 1; double range = orHigh - orLow;
            bool completeRange = openingBars == OpeningRangeMinutes && range > 0;
            if (!completeRange) phase = 9;
            else if (UseAdaptiveOrFilter)
            {
                if (orHistory.Count < OrLookbackSessions) phase = 9;
                else
                {
                    var h = orHistory.GetRange(orHistory.Count - OrLookbackSessions, OrLookbackSessions);
                    if (range < Quantile(h, MinOrPercentile) || range > Quantile(h, MaxOrPercentile)) phase = 9;
                }
            }
            // Do not let missing-data or shortened sessions distort later
            // adaptive opening-range percentiles.
            if (completeRange) orHistory.Add(range);
        }

        private bool UpdateFiveMinuteBar(DateTime et)
        {
            signalOpen = Open[0]; signalHigh = High[0]; signalLow = Low[0]; signalClose = Close[0];
            if (lastMinuteClose == DateTime.MinValue || (et - lastMinuteClose).TotalMinutes != 1)
                fiveMinuteCount = 0;
            lastMinuteClose = et;
            if (fiveMinuteCount == 0)
            {
                fiveOpen = Open[0]; fiveHigh = High[0]; fiveLow = Low[0];
            }
            else
            {
                fiveHigh = Math.Max(fiveHigh, High[0]);
                fiveLow = Math.Min(fiveLow, Low[0]);
            }
            fiveClose = Close[0];
            fiveMinuteCount++;
            if (et.Minute % 5 != 0)
                return SignalTimeframeMinutes == 1;

            bool complete = fiveMinuteCount == 5;
            if (complete)
            {
                double tr = double.IsNaN(previousFiveClose) ? fiveHigh - fiveLow
                    : Math.Max(fiveHigh - fiveLow,
                        Math.Max(Math.Abs(fiveHigh - previousFiveClose), Math.Abs(fiveLow - previousFiveClose)));
                atrFive = atrSamples == 0 ? tr : atrFive + (tr - atrFive) / TrailingAtrPeriod;
                atrSamples++;
                previousFiveClose = fiveClose;
                if (SignalTimeframeMinutes == 5)
                {
                    signalOpen = fiveOpen; signalHigh = fiveHigh;
                    signalLow = fiveLow; signalClose = fiveClose;
                }
            }
            fiveMinuteCount = 0;
            return SignalTimeframeMinutes == 1 || complete;
        }

        private void UpdateManagedPosition(DateTime et)
        {
            if (!UseBreakeven && !UseSpeedExit && !UseTrailingStop) return;
            if (entryTimeEt == DateTime.MinValue || double.IsNaN(initialStop) || Position.Quantity <= 0) return;
            if (breakevenExitSubmitted) return;
            bool isLong = Position.MarketPosition == MarketPosition.Long;
            double entry = Position.AveragePrice;
            double risk = Math.Abs(entry - initialStop);
            double excursion = isLong ? High[0] - entry : entry - Low[0];
            bestHigh = Math.Max(bestHigh, High[0]); bestLow = Math.Min(bestLow, Low[0]);

            if (UseSpeedExit && speedState != 1 && !slowExitSubmitted)
            {
                double milestone = SpeedMilestoneMode == "initial_r"
                    ? SpeedMilestoneValue * risk : SpeedMilestoneValue;
                double elapsed = (et - entryTimeEt).TotalMinutes;
                if (excursion >= milestone)
                {
                    if (elapsed <= SpeedWindowMinutes) speedState = 1;
                    else
                    {
                        speedState = 2;
                        int exitQty = (int)Math.Floor(entrySumFilled * SlowExitFraction);
                        if (SlowExitFraction >= 1) exitQty = Position.Quantity;
                        exitQty = Math.Min(exitQty, Position.Quantity);
                        if (exitQty > 0)
                        {
                            slowExitSubmitted = true;
                            if (isLong) ExitLong(exitQty, "OrbSlowExit", "OrbLong");
                            else ExitShort(exitQty, "OrbSlowExit", "OrbShort");
                        }
                    }
                }
            }

            if (stopOrder == null || (stopOrder.OrderState != OrderState.Working
                && stopOrder.OrderState != OrderState.Accepted && stopOrder.OrderState != OrderState.PartFilled))
                return;
            double proposed = managedStop;
            if (UseBreakeven && !breakevenActive)
            {
                double trigger = BreakevenTriggerMode == "initial_r"
                    ? BreakevenTriggerValue * risk
                    : BreakevenTriggerValue * Math.Abs(originalTarget - entry);
                if (excursion >= trigger) breakevenTriggered = true;
                if (breakevenTriggered)
                {
                    // A sell stop at entry is invalid after a long bar closes below entry.
                    // A market exit on the next bar matches a gap through the new stop.
                    if ((isLong && Close[0] <= entry) || (!isLong && Close[0] >= entry))
                    {
                        if (slowExitSubmitted) return;
                        if (!breakevenExitSubmitted)
                        {
                            breakevenExitSubmitted = true;
                            if (isLong) ExitLong(Position.Quantity, "OrbBreakevenGap", "OrbLong");
                            else ExitShort(Position.Quantity, "OrbBreakevenGap", "OrbShort");
                        }
                        return;
                    }
                    proposed = isLong ? Math.Max(proposed, entry) : Math.Min(proposed, entry);
                }
            }
            if (UseTrailingStop && excursion >= TrailingActivationR * risk
                && atrSamples >= TrailingAtrPeriod && !double.IsNaN(atrFive))
            {
                double raw = isLong ? bestHigh - TrailingAtrMultiple * atrFive
                    : bestLow + TrailingAtrMultiple * atrFive;
                double candidate = isLong ? FloorToTick(raw) : CeilToTick(raw);
                proposed = isLong ? Math.Max(proposed, candidate) : Math.Min(proposed, candidate);
                trailingActive = true;
            }
            // A NinjaTrader sell stop must be below the current market (buy stop above it).
            proposed = isLong ? Math.Min(proposed, FloorToTick(Close[0] - TickSize))
                : Math.Max(proposed, CeilToTick(Close[0] + TickSize));
            bool tighter = isLong ? proposed > managedStop + TickSize * 0.001
                : proposed < managedStop - TickSize * 0.001;
            if (tighter)
            {
                ChangeOrder(stopOrder, stopOrder.Quantity, 0, proposed);
                managedStop = proposed;
            }
            if (breakevenTriggered && (isLong ? managedStop >= entry : managedStop <= entry))
                breakevenActive = true;
        }

        private void SubmitEntry(bool isLong, double stop)
        {
            stop = isLong ? FloorToTick(stop) : CeilToTick(stop);
            double sizingEntry = Close[0];
            if (State == State.Realtime)
            {
                double quote = isLong ? GetCurrentAsk() : GetCurrentBid();
                if (quote > 0) sizingEntry = quote;
            }
            double sizingRiskDistance = UseFixedPointStopLoss
                ? FixedStopLossPoints
                : Math.Abs(sizingEntry - stop);
            double riskPerContract = sizingRiskDistance * Instrument.MasterInstrument.PointValue;
            int qty = riskPerContract > 0 ? Math.Min(Quantity, (int)Math.Floor(MaxRiskDollars / riskPerContract)) : 0;
            if (qty <= 0) { ResetBreakout(); return; }
            string signal = isLong ? "OrbLong" : "OrbShort";
            pendingEntryStop = stop;
            entrySumFilled = 0; entryFillValue = 0; entryCounted = false;
            entryOrder = stopOrder = targetOrder = null;
            entryTimeEt = DateTime.MinValue;
            initialStop = double.NaN; originalTarget = double.NaN; managedStop = double.NaN;
            breakevenActive = breakevenTriggered = breakevenExitSubmitted = trailingActive = slowExitSubmitted = false;
            speedState = 0;
            managedTradeProfit = 0; managedTradeSeen = false;
            if (isLong) EnterLong(qty, signal); else EnterShort(qty, signal);
            // Phase 3 means that an entry has been submitted but has not yet
            // produced its first execution. A rejected/cancelled zero-fill
            // order must not consume a daily entry.
            phase = 3; breakoutSide = 0;
        }

        protected override void OnOrderUpdate(Order order, double limitPrice, double stopPrice,
            int quantity, int filled, double averageFillPrice, OrderState orderState,
            DateTime time, ErrorCode error, string nativeError)
        {
            if (order == null) return;

            bool isEntry = order.Name == "OrbLong" || order.Name == "OrbShort";
            if (isEntry)
            {
                entryOrder = order;
                entryRequestedQuantity = quantity;
            }
            else if (order.Name == "OrbStop") stopOrder = order;
            else if (order.Name == "OrbTarget") targetOrder = order;
            else if (order.Name == "OrbSlowExit" &&
                (orderState == OrderState.Rejected || (orderState == OrderState.Cancelled && filled == 0)))
                slowExitSubmitted = false;
            else if (order.Name == "OrbBreakevenGap" &&
                (orderState == OrderState.Rejected || (orderState == OrderState.Cancelled && filled == 0)))
                breakevenExitSubmitted = false;

            if (error != ErrorCode.NoError || orderState == OrderState.Rejected)
                Print(string.Format("{0:O} {1} order error: {2} {3}", time, order.Name, error, nativeError));

            if (!isEntry) return;

            if ((orderState == OrderState.Rejected || orderState == OrderState.Cancelled) && filled == 0)
            {
                pendingEntryStop = double.NaN;
                ResetEntryTracking();
                ResetBreakout();
            }
            else if (orderState == OrderState.Cancelled && filled > 0)
            {
                // All filled quantity has already been protected by its
                // execution callback; only the unfilled remainder was cancelled.
                pendingEntryStop = double.NaN;
                entryOrder = null;
            }
        }

        protected override void OnExecutionUpdate(Execution execution, string executionId, double price,
            int quantity, MarketPosition marketPosition, string orderId, DateTime time)
        {
            if (execution == null || execution.Order == null) return;

            if (execution.Order.Name == "OrbStop" || execution.Order.Name == "OrbTarget")
            {
                if (marketPosition == MarketPosition.Flat)
                {
                    stopOrder = targetOrder = null;
                    ResetEntryTracking();
                }
                return;
            }
            if (execution.Order.Name == "OrbSlowExit" || execution.Order.Name == "OrbBreakevenGap")
            {
                if (marketPosition == MarketPosition.Flat)
                {
                    stopOrder = targetOrder = null;
                    ResetEntryTracking();
                }
                return;
            }

            bool isLongEntry = execution.Order.Name == "OrbLong";
            bool isShortEntry = execution.Order.Name == "OrbShort";
            if ((!isLongEntry && !isShortEntry) || double.IsNaN(pendingEntryStop) || quantity <= 0) return;

            entryOrder = execution.Order;
            entrySumFilled += quantity;
            entryFillValue += price * quantity;
            if (!entryCounted)
            {
                entryCounted = true;
                entriesToday++;
                phase = entriesToday >= MaxEntriesPerDay ? 9 : 1;
            }

            // Build the cumulative average from the passed-by-value execution
            // data rather than reading a mutable Order.AverageFillPrice value.
            double fill = entryFillValue / entrySumFilled;
            // Preserve the original structural stop calculation even in fixed-stop
            // mode because it remains one of the two target-distance candidates.
            double structuralRiskDistance = Math.Abs(fill - pendingEntryStop);
            double activeStop = pendingEntryStop;
            double targetRiskDistance = structuralRiskDistance;
            if (UseFixedPointStopLoss)
            {
                activeStop = isLongEntry
                    ? FloorToTick(fill - FixedStopLossPoints)
                    : CeilToTick(fill + FixedStopLossPoints);
                targetRiskDistance = Math.Max(structuralRiskDistance, FixedStopLossPoints);
            }
            double target = RoundToTick(fill + (isLongEntry ? 1 : -1)
                * targetRiskDistance * RiskRewardMultiple);
            if (entryTimeEt == DateTime.MinValue)
            {
                entryTimeEt = EasternTime(time);
                bestHigh = bestLow = fill;
            }
            initialStop = activeStop; originalTarget = target; managedStop = activeStop;
            int filledQuantity = entrySumFilled;
            if (isLongEntry)
            {
                stopOrder = ExitLongStopMarket(0, true, filledQuantity, activeStop, "OrbStop", "OrbLong");
                if (!(UseTrailingStop && RunnerExitMode == "trail_only"))
                    targetOrder = ExitLongLimit(0, true, filledQuantity, target, "OrbTarget", "OrbLong");
            }
            else
            {
                stopOrder = ExitShortStopMarket(0, true, filledQuantity, activeStop, "OrbStop", "OrbShort");
                if (!(UseTrailingStop && RunnerExitMode == "trail_only"))
                    targetOrder = ExitShortLimit(0, true, filledQuantity, target, "OrbTarget", "OrbShort");
            }
            // Some providers can expose OrderState.Filled before every execution
            // callback for that order has been processed. Keep accepting callbacks
            // until their quantities reconcile to the submitted entry quantity.
            int expectedQuantity = entryRequestedQuantity > 0
                ? entryRequestedQuantity
                : execution.Order.Quantity;
            if (execution.Order.OrderState == OrderState.Filled
                && expectedQuantity > 0
                && entrySumFilled >= expectedQuantity)
                pendingEntryStop = double.NaN;
        }

        private void ResetSession(DateTime date)
        {
            bool entryCancellationPending = CancelWorkingEntry();
            sessionDate = date; orHigh = double.MinValue; orLow = double.MaxValue;
            cumulativePv = cumulativeVolume = 0; openingBars = entriesToday = 0; phase = 0; breakoutSide = 0;
            consecutiveLossesToday = 0; dayStartProfit = SystemPerformance.AllTrades.TradesPerformance.Currency.CumProfit;
            peakEquity = Math.Max(peakEquity, CurrentEquity()); observedTrades = SystemPerformance.AllTrades.Count;
            if (Position.MarketPosition == MarketPosition.Flat && !entryCancellationPending)
            {
                pendingEntryStop = double.NaN;
                ResetEntryTracking();
            }
        }

        private bool CancelWorkingEntry()
        {
            if (entryOrder == null) return false;
            OrderState state = entryOrder.OrderState;
            if (state == OrderState.Accepted || state == OrderState.Submitted || state == OrderState.Working
                || state == OrderState.PartFilled || state == OrderState.ChangePending)
            {
                CancelOrder(entryOrder);
                return true;
            }
            return false;
        }

        private void ResetEntryTracking()
        {
            entryOrder = null;
            entrySumFilled = 0;
            entryRequestedQuantity = 0;
            entryFillValue = 0;
            entryCounted = false;
        }
        private void UpdateCompletedEma(DateTime et, double close)
        {
            DateTime bin = new DateTime(et.Year, et.Month, et.Day, et.Hour, (et.Minute / 15) * 15, 0);
            if (emaBinStart == DateTime.MinValue)
            {
                emaBinStart = bin;
                emaBinClose = close;
                return;
            }
            if (bin == emaBinStart)
            {
                emaBinClose = close;
                return;
            }

            double alpha = 2.0 / (EmaPeriod + 1.0);
            completedEma = emaSampleCount == 0
                ? emaBinClose
                : alpha * emaBinClose + (1.0 - alpha) * completedEma;
            emaSampleCount++;
            completedEmaHistory.Add(completedEma);
            emaBinStart = bin;
            emaBinClose = close;
        }
        private void StartRetest(int side, DateTime time) { phase = 2; breakoutSide = side; breakoutTime = time; }
        private void ResetBreakout() { phase = 1; breakoutSide = 0; }
        private DateTime EasternTime(DateTime value) { return System.TimeZoneInfo.ConvertTime(value, applicationTimeZone, eastern); }
        private double CurrentEquity() { return SystemPerformance.AllTrades.TradesPerformance.Currency.CumProfit + Position.GetUnrealizedProfitLoss(PerformanceUnit.Currency, Close[0]); }
        private bool RiskHalted(double equity) { return dayStartProfit - equity >= DailyLossLimit || peakEquity - equity >= MaxDrawdown || consecutiveLossesToday >= MaxConsecutiveLossesPerDay; }
        private void UpdateCompletedTrades()
        {
            if (UseSpeedExit)
            {
                while (observedTrades < SystemPerformance.AllTrades.Count)
                {
                    managedTradeProfit += SystemPerformance.AllTrades[observedTrades++].ProfitCurrency;
                    managedTradeSeen = true;
                }
                if (Position.MarketPosition == MarketPosition.Flat && managedTradeSeen)
                {
                    consecutiveLossesToday = managedTradeProfit < 0 ? consecutiveLossesToday + 1 : 0;
                    managedTradeProfit = 0; managedTradeSeen = false;
                }
                return;
            }
            while (observedTrades < SystemPerformance.AllTrades.Count)
            {
                Trade trade = SystemPerformance.AllTrades[observedTrades++];
                consecutiveLossesToday = trade.ProfitCurrency < 0 ? consecutiveLossesToday + 1 : 0;
            }
        }
        private static double Quantile(List<double> source, double q) { source.Sort(); double p = (source.Count - 1) * q; int lo = (int)Math.Floor(p), hi = (int)Math.Ceiling(p); return source[lo] + (source[hi] - source[lo]) * (p - lo); }
        private double FloorToTick(double p) { return Math.Floor(p / TickSize) * TickSize; }
        private double CeilToTick(double p) { return Math.Ceiling(p / TickSize) * TickSize; }
        // Python's round() (used by Backtest Lab) resolves exact half ticks to the
        // nearest even tick. NinjaTrader's helper resolves half ticks differently.
        private double RoundToTick(double p)
        {
            return Math.Round(p / TickSize, MidpointRounding.ToEven) * TickSize;
        }

        [NinjaScriptProperty, Range(1, 120), Display(Name="Opening range minutes", GroupName="Signal", Order=1)] public int OpeningRangeMinutes { get; set; }
        [NinjaScriptProperty, Display(Name="Session start (HHmmss)", GroupName="Time", Order=1)] public int SessionStart { get; set; }
        [NinjaScriptProperty, Display(Name="Session end (HHmmss)", GroupName="Time", Order=2)] public int SessionEnd { get; set; }
        [NinjaScriptProperty, Display(Name="Entry cutoff (HHmmss)", GroupName="Time", Order=3)] public int EntryCutoff { get; set; }
        [NinjaScriptProperty, Display(Name="Force flat (HHmmss)", GroupName="Time", Order=4)] public int ForceFlatTime { get; set; }
        [NinjaScriptProperty, Range(1, 500), Display(Name="EMA period", GroupName="Signal", Order=2)] public int EmaPeriod { get; set; }
        [NinjaScriptProperty, Range(1, 50), Display(Name="EMA slope bars", GroupName="Signal", Order=3)] public int EmaSlopeBars { get; set; }
        [NinjaScriptProperty, Range(5, 100), Display(Name="OR lookback sessions", GroupName="Signal", Order=4)] public int OrLookbackSessions { get; set; }
        [NinjaScriptProperty, Range(0, 1), Display(Name="Minimum OR percentile", GroupName="Signal", Order=5)] public double MinOrPercentile { get; set; }
        [NinjaScriptProperty, Range(0, 1), Display(Name="Maximum OR percentile", GroupName="Signal", Order=6)] public double MaxOrPercentile { get; set; }
        [NinjaScriptProperty, Range(0, 20), Display(Name="Breakout buffer ticks", GroupName="Signal", Order=7)] public int BreakoutBufferTicks { get; set; }
        [NinjaScriptProperty, Range(0, 20), Display(Name="Retest tolerance ticks", GroupName="Signal", Order=8)] public int RetestToleranceTicks { get; set; }
        [NinjaScriptProperty, Range(1, 240), Display(Name="Breakout expiry minutes", GroupName="Signal", Order=9)] public int BreakoutExpiryMinutes { get; set; }
        [NinjaScriptProperty, Range(0, 20), Display(Name="Stop buffer ticks", GroupName="Signal", Order=10)] public int StopBufferTicks { get; set; }
        [NinjaScriptProperty, Range(1, 100), Display(Name="Minimum stop ticks", GroupName="Signal", Order=11)] public int MinStopTicks { get; set; }
        [NinjaScriptProperty, Range(0.1, 20), Display(Name="Risk/reward multiple", GroupName="Signal", Order=12)] public double RiskRewardMultiple { get; set; }
        [NinjaScriptProperty, Range(1, 20), Display(Name="Maximum entries/day", GroupName="Signal", Order=13)] public int MaxEntriesPerDay { get; set; }
        [NinjaScriptProperty, Display(Name="Use fixed point stop", GroupName="Stop/Target", Order=1)] public bool UseFixedPointStopLoss { get; set; }
        [NinjaScriptProperty, Range(0.25, 1000), Display(Name="Fixed stop loss points", GroupName="Stop/Target", Order=2)] public double FixedStopLossPoints { get; set; }
        [NinjaScriptProperty, Display(Name="Trade long", GroupName="Direction", Order=1)] public bool TradeLong { get; set; }
        [NinjaScriptProperty, Display(Name="Trade short", GroupName="Direction", Order=2)] public bool TradeShort { get; set; }
        [NinjaScriptProperty, Display(Name="Adaptive OR filter", GroupName="Filters", Order=1)] public bool UseAdaptiveOrFilter { get; set; }
        [NinjaScriptProperty, Display(Name="VWAP filter", GroupName="Filters", Order=2)] public bool UseVwapFilter { get; set; }
        [NinjaScriptProperty, Display(Name="EMA filter", GroupName="Filters", Order=3)] public bool UseEmaFilter { get; set; }
        [NinjaScriptProperty, Display(Name="EMA slope filter", GroupName="Filters", Order=4)] public bool UseEmaSlopeFilter { get; set; }
        [NinjaScriptProperty, Display(Name="Breakout buffer filter", GroupName="Filters", Order=5)] public bool UseBreakoutBufferFilter { get; set; }
        [NinjaScriptProperty, Display(Name="Retest filter", GroupName="Filters", Order=6)] public bool UseRetestFilter { get; set; }
        [NinjaScriptProperty, Display(Name="Directional retest close", GroupName="Filters", Order=7)] public bool UseDirectionalRetestCloseFilter { get; set; }
        [NinjaScriptProperty, Display(Name="Breakout expiry filter", GroupName="Filters", Order=8)] public bool UseBreakoutExpiryFilter { get; set; }
        [NinjaScriptProperty, Display(Name="Midpoint invalidation", GroupName="Filters", Order=9)] public bool UseMidpointInvalidationFilter { get; set; }
        [NinjaScriptProperty, Range(1, 20), Display(Name="Requested quantity", GroupName="Risk", Order=1)] public int Quantity { get; set; }
        [NinjaScriptProperty, Range(1, 10000), Display(Name="Max risk/trade ($)", GroupName="Risk", Order=2)] public double MaxRiskDollars { get; set; }
        [NinjaScriptProperty, Range(1, 10000), Display(Name="Daily loss limit ($)", GroupName="Risk", Order=3)] public double DailyLossLimit { get; set; }
        [NinjaScriptProperty, Range(1, 100000), Display(Name="Max drawdown ($)", GroupName="Risk", Order=4)] public double MaxDrawdown { get; set; }
        [NinjaScriptProperty, Range(1, 20), Display(Name="Max consecutive losses/day", GroupName="Risk", Order=5)] public int MaxConsecutiveLossesPerDay { get; set; }
        [NinjaScriptProperty, Range(1, 5), Display(Name="Signal candle minutes (1 or 5)", GroupName="Optional entry", Order=1)] public int SignalTimeframeMinutes { get; set; }
        [NinjaScriptProperty, Display(Name="Move stop to breakeven", GroupName="Optional breakeven", Order=1)] public bool UseBreakeven { get; set; }
        [NinjaScriptProperty, Display(Name="Trigger basis (target_fraction or initial_r)", GroupName="Optional breakeven", Order=2)] public string BreakevenTriggerMode { get; set; }
        [NinjaScriptProperty, Range(0.01, 100), Display(Name="Trigger value", GroupName="Optional breakeven", Order=3)] public double BreakevenTriggerValue { get; set; }
        [NinjaScriptProperty, Display(Name="Speed based exit", GroupName="Optional speed", Order=1)] public bool UseSpeedExit { get; set; }
        [NinjaScriptProperty, Display(Name="Milestone basis (points or initial_r)", GroupName="Optional speed", Order=2)] public string SpeedMilestoneMode { get; set; }
        [NinjaScriptProperty, Range(0.01, 1000), Display(Name="Milestone value", GroupName="Optional speed", Order=3)] public double SpeedMilestoneValue { get; set; }
        [NinjaScriptProperty, Range(1, 240), Display(Name="Fast move deadline (minutes)", GroupName="Optional speed", Order=4)] public int SpeedWindowMinutes { get; set; }
        [NinjaScriptProperty, Range(0.01, 1), Display(Name="Slow exit fraction", GroupName="Optional speed", Order=5)] public double SlowExitFraction { get; set; }
        [NinjaScriptProperty, Display(Name="ATR trailing stop", GroupName="Optional trail", Order=1)] public bool UseTrailingStop { get; set; }
        [NinjaScriptProperty, Range(0.01, 100), Display(Name="Activate after initial R", GroupName="Optional trail", Order=2)] public double TrailingActivationR { get; set; }
        [NinjaScriptProperty, Range(1, 100), Display(Name="5-minute ATR period", GroupName="Optional trail", Order=3)] public int TrailingAtrPeriod { get; set; }
        [NinjaScriptProperty, Range(0.01, 100), Display(Name="ATR distance multiple", GroupName="Optional trail", Order=4)] public double TrailingAtrMultiple { get; set; }
        [NinjaScriptProperty, Display(Name="Runner exit (target_or_trail or trail_only)", GroupName="Optional trail", Order=5)] public string RunnerExitMode { get; set; }
    }
}
