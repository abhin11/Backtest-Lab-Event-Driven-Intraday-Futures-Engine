from __future__ import annotations

from dataclasses import dataclass, field, replace
from math import floor
import pandas as pd
import numpy as np

from .data import validate_ohlcv
from .orders import Position
from .risk import RiskConfig
from .results import BacktestResult
from .metrics import calculate_metrics
from .strategy import BUY, SELL, NONE, CLOSE, OrderIntent


@dataclass
class BacktestConfig:
    initial_balance: float = 100_000.0
    risk_per_trade: float | None = None
    fixed_quantity: float | None = None
    commission: float = 0.0
    commission_per_contract: float = 0.0
    spread: float = 0.0
    slippage: float = 0.0
    contract_multiplier: float = 1.0
    integer_quantity: bool = False
    risk: RiskConfig = field(default_factory=RiskConfig)
    periods_per_year: int | None = None
    conservative_intrabar: bool = True
    tick_size: float | None = None
    close_open_position_at_end: bool = False


class Backtester:
    def __init__(
        self,
        initial_balance=100_000,
        risk_per_trade=None,
        commission=0,
        commission_per_contract=0,
        spread=0,
        slippage=0,
        contract_multiplier=1,
        integer_quantity=False,
        risk=None,
        periods_per_year=None,
        conservative_intrabar=True,
        config=None,
    ):
        if config is not None:
            self.config = config
        else:
            self.config = BacktestConfig(
                initial_balance=initial_balance,
                risk_per_trade=risk_per_trade,
                commission=commission,
                commission_per_contract=commission_per_contract,
                spread=spread,
                slippage=slippage,
                contract_multiplier=contract_multiplier,
                integer_quantity=integer_quantity,
                risk=risk or RiskConfig(),
                periods_per_year=periods_per_year,
                conservative_intrabar=conservative_intrabar,
            )

        if self.config.initial_balance <= 0:
            raise ValueError("initial_balance must be positive")
        if self.config.risk_per_trade is not None and self.config.risk_per_trade <= 0:
            raise ValueError("risk_per_trade must be positive")
        if self.config.fixed_quantity is not None and self.config.fixed_quantity <= 0:
            raise ValueError("fixed_quantity must be positive")
        if (
            self.config.commission < 0
            or self.config.commission_per_contract < 0
            or self.config.spread < 0
            or self.config.slippage < 0
        ):
            raise ValueError("commission, spread and slippage cannot be negative")
        if self.config.contract_multiplier <= 0:
            raise ValueError("contract_multiplier must be positive")

    def _execution_price(self, raw_price, direction, is_entry):
        # Spread is a full bid/ask width. Long buys at ask and sells at bid;
        # short sells at bid and buys back at ask. Slippage worsens each fill.
        half = self.config.spread / 2.0
        if direction == "LONG":
            price = raw_price + half if is_entry else raw_price - half
            price += self.config.slippage if is_entry else -self.config.slippage
        else:
            price = raw_price - half if is_entry else raw_price + half
            price -= self.config.slippage if is_entry else -self.config.slippage
        if self.config.tick_size:
            price = round(price / self.config.tick_size) * self.config.tick_size
        return float(price)

    def _commission(self, quantity):
        # commission is a fixed per-order fee; commission_per_contract scales by size.
        return float(self.config.commission + self.config.commission_per_contract * quantity)

    def _position_size(self, balance, entry, stop, direction, intent_quantity):
        if stop is None:
            raise ValueError("A stop_loss is required for risk-based position sizing")
        if intent_quantity is not None:
            requested_qty = float(intent_quantity)
        elif self.config.fixed_quantity is not None:
            requested_qty = float(self.config.fixed_quantity)
        elif self.config.risk_per_trade is not None:
            requested_qty = float("inf")
        else:
            raise ValueError(
                "Provide strategy quantity, fixed_quantity, or risk_per_trade with a stop_loss"
            )
        stop_fill = self._execution_price(stop, direction, is_entry=False)
        risk_per_unit = abs(entry - stop_fill) * self.config.contract_multiplier
        if risk_per_unit <= 0:
            raise ValueError("Stop loss must differ from entry price")

        # Include estimated entry/exit commissions in the cap. A configured
        # quantity is a requested size; the risk ceiling still constrains it.
        per_unit_cost = risk_per_unit + 2.0 * self.config.commission_per_contract
        fixed_round_trip_fees = 2.0 * self.config.commission
        limits = []
        if self.config.risk_per_trade is not None:
            limits.append(balance * self.config.risk_per_trade)
        if self.config.risk.max_risk_per_trade is not None:
            limits.append(float(self.config.risk.max_risk_per_trade))
        risk_budget = min(limits) if limits else None
        if risk_budget is not None:
            available = risk_budget - fixed_round_trip_fees
            capped_qty = max(0.0, available / per_unit_cost) if available > 0 else 0.0
            requested_qty = min(requested_qty, capped_qty)
        qty = requested_qty

        if self.config.integer_quantity:
            qty = floor(qty)

        return float(qty)

    def _validate_intent(self, intent, entry_price):
        if intent is None:
            return None
        if isinstance(intent, str):
            intent = OrderIntent(intent)
        if intent.direction == CLOSE:
            return intent
        if intent.direction not in (BUY, SELL):
            raise ValueError(f"Unknown signal: {intent.direction}")

        if intent.stop_distance is not None:
            if intent.stop_distance <= 0:
                raise ValueError("stop_distance must be positive")
            if intent.stop_loss is not None:
                raise ValueError("Provide either stop_loss or stop_distance, not both")
            stop_loss = (
                entry_price - intent.stop_distance
                if intent.direction == BUY
                else entry_price + intent.stop_distance
            )
            intent = replace(intent, stop_loss=float(stop_loss))

        if intent.stop_loss is not None:
            if self.config.tick_size:
                intent = replace(
                    intent,
                    stop_loss=float(round(intent.stop_loss / self.config.tick_size) * self.config.tick_size),
                )
            if intent.direction == BUY and intent.stop_loss >= entry_price:
                raise ValueError("Long stop_loss must be below entry price")
            if intent.direction == SELL and intent.stop_loss <= entry_price:
                raise ValueError("Short stop_loss must be above entry price")

        metadata = intent.metadata or {}
        minimum_target_r = metadata.get("minimum_target_r_multiple")
        if intent.take_profit is not None and minimum_target_r is not None:
            if float(minimum_target_r) <= 0 or intent.stop_loss is None:
                raise ValueError("minimum_target_r_multiple requires a positive value and stop_loss")
            existing_distance = abs(float(intent.take_profit) - entry_price)
            minimum_distance = abs(entry_price - intent.stop_loss) * float(minimum_target_r)
            target_distance = max(existing_distance, minimum_distance)
            take_profit = (
                entry_price + target_distance
                if intent.direction == BUY
                else entry_price - target_distance
            )
            if self.config.tick_size:
                take_profit = round(take_profit / self.config.tick_size) * self.config.tick_size
            metadata = {
                **metadata,
                "actual_stop_distance": abs(entry_price - intent.stop_loss),
                "vwap_target_distance": existing_distance,
                "fixed_stop_target_distance": minimum_distance,
                "target_distance": target_distance,
            }
            intent = replace(intent, take_profit=float(take_profit), metadata=metadata)

        if intent.risk_reward is not None:
            if intent.risk_reward <= 0:
                raise ValueError("risk_reward must be positive")
            if intent.stop_loss is None:
                raise ValueError("risk_reward requires a stop_loss")
            if intent.take_profit is not None:
                raise ValueError("Provide either take_profit or risk_reward, not both")

            risk_distance = abs(entry_price - intent.stop_loss)
            metadata = intent.metadata or {}
            reference_stop = metadata.get("target_reference_stop_loss")
            if metadata.get("target_uses_max_stop_distance") and reference_stop is not None:
                reference_distance = abs(entry_price - float(reference_stop))
                risk_distance = max(risk_distance, reference_distance)
                metadata = {
                    **metadata,
                    "actual_stop_distance": abs(entry_price - intent.stop_loss),
                    "original_stop_distance": reference_distance,
                    "target_distance": risk_distance * intent.risk_reward,
                    "target_distance_rule": "max(fixed_stop, original_stop) * R",
                }
            if intent.direction == BUY:
                take_profit = entry_price + risk_distance * intent.risk_reward
            else:
                take_profit = entry_price - risk_distance * intent.risk_reward
            if self.config.tick_size:
                take_profit = round(take_profit / self.config.tick_size) * self.config.tick_size
            intent = replace(intent, take_profit=float(take_profit), metadata=metadata)

        if intent.take_profit is not None:
            if intent.direction == BUY and intent.take_profit <= entry_price:
                raise ValueError("Long take_profit must be above entry price")
            if intent.direction == SELL and intent.take_profit >= entry_price:
                raise ValueError("Short take_profit must be below entry price")
        return intent

    def run(self, strategy, data):
        df = validate_ohlcv(data)
        strategy.on_start(df)

        balance = float(self.config.initial_balance)
        position = None
        trades = []
        equity_records = []
        peak_equity = balance
        daily_start_equity = balance
        current_day = df["timestamp"].iloc[0].date()
        trades_today = 0
        consecutive_losses_today = 0
        halt_reason = None
        halt_log = []
        entry_log = []

        pending_intent = None
        managed_trade = None
        pending_partial = None

        def unrealized(mark_price):
            if position is None:
                return 0.0
            if position.direction == "LONG":
                return (
                    (mark_price - position.entry_price)
                    * position.quantity
                    * self.config.contract_multiplier
                )
            return (
                (position.entry_price - mark_price)
                * position.quantity
                * self.config.contract_multiplier
            )

        def equity(mark_price):
            return balance + unrealized(mark_price)

        def close_position(exit_raw_price, exit_time, reason):
            nonlocal position, balance, trades_today, consecutive_losses_today, managed_trade, pending_partial
            exit_price = self._execution_price(
                exit_raw_price, position.direction, is_entry=False
            )
            gross = (
                (exit_price - position.entry_price) * position.quantity * self.config.contract_multiplier
                if position.direction == "LONG"
                else (position.entry_price - exit_price) * position.quantity * self.config.contract_multiplier
            )
            exit_fee = self._commission(position.quantity)
            fees = position.entry_fee + exit_fee
            net = gross - fees
            balance += gross - exit_fee

            if managed_trade is not None:
                managed_trade["gross"] += gross
                managed_trade["fees"] += exit_fee
                managed_trade["legs"].append({"time": exit_time, "price": exit_price,
                                               "quantity": position.quantity, "reason": reason})
                gross = managed_trade["gross"]
                fees = managed_trade["fees"]
                net = gross - fees

            risk_per_unit = (
                abs(position.entry_price - (managed_trade["initial_stop"] if managed_trade else position.stop_loss))
                if position.stop_loss is not None else None
            )
            initial_risk = risk_per_unit * (managed_trade["initial_quantity"] if managed_trade else position.quantity) if risk_per_unit else None
            if initial_risk is not None:
                initial_risk *= self.config.contract_multiplier
            r_multiple = net / initial_risk if initial_risk and initial_risk > 0 else np.nan

            trade = {
                "entry_time": position.entry_time,
                "exit_time": exit_time,
                "direction": position.direction,
                "entry_price": position.entry_price,
                "exit_price": exit_price,
                "quantity": managed_trade["initial_quantity"] if managed_trade else position.quantity,
                "stop_loss": managed_trade["initial_stop"] if managed_trade else position.stop_loss,
                "take_profit": managed_trade["initial_target"] if managed_trade else position.take_profit,
                "gross_pnl": gross,
                "fees": fees,
                "net_pnl": net,
                "r_multiple": r_multiple,
                "holding_time": exit_time - position.entry_time,
                "exit_reason": reason,
            }
            if managed_trade is not None:
                trade["exit_legs"] = str(managed_trade["legs"])
                trade["partial_exit_count"] = len(managed_trade["legs"]) - 1
                trade["breakeven_activated"] = managed_trade["breakeven"]
                trade["trailing_activated"] = managed_trade["trailing"]
                trade["speed_class"] = managed_trade["speed_class"]
            if position.metadata and position.metadata.get("entry_setup"):
                for key in ("entry_setup", "failed_breakout_side", "failed_breakout_extreme",
                            "consolidation_high", "consolidation_low", "or_high_at_signal",
                            "or_low_at_signal", "day_high_at_signal", "day_low_at_signal",
                            "or_boundary_distance_points", "day_extreme_distance_points",
                            "or_boundary_before_target", "day_extreme_before_target"):
                    trade[key] = position.metadata.get(key)
            trades.append(trade)
            trades_today += 1
            consecutive_losses_today = consecutive_losses_today + 1 if net < 0 else 0
            position = None
            managed_trade = None
            pending_partial = None
            strategy.on_position_closed(exit_time, reason)

        def partial_close(raw_price, ts, quantity):
            nonlocal balance
            price = self._execution_price(raw_price, position.direction, is_entry=False)
            gross = ((price - position.entry_price) if position.direction == "LONG"
                     else (position.entry_price - price)) * quantity * self.config.contract_multiplier
            fee = self._commission(quantity)
            balance += gross - fee
            managed_trade["gross"] += gross
            managed_trade["fees"] += fee
            managed_trade["legs"].append({"time": ts, "price": price,
                                           "quantity": quantity, "reason": "slow_milestone_partial"})
            position.quantity -= quantity
            managed_trade["partial_done"] = True

        def can_open(now_equity):
            nonlocal halt_reason
            daily_loss = daily_start_equity - now_equity
            drawdown = peak_equity - now_equity

            limits = self.config.risk
            if limits.max_daily_loss is not None and daily_loss >= limits.max_daily_loss:
                halt_reason = "max_daily_loss"
                return False
            if limits.max_drawdown is not None and drawdown >= limits.max_drawdown:
                halt_reason = "max_drawdown"
                return False
            if limits.max_trades_per_day is not None and trades_today >= limits.max_trades_per_day:
                halt_reason = "max_trades_per_day"
                return False
            if (
                limits.max_consecutive_losses_per_day is not None
                and consecutive_losses_today >= limits.max_consecutive_losses_per_day
            ):
                halt_reason = "max_consecutive_losses_per_day"
                return False
            return True

        for i in range(len(df)):
            row = df.iloc[i]
            ts = row["timestamp"]

            if ts.date() != current_day:
                current_day = ts.date()
                daily_start_equity = equity(float(row["open"]))
                trades_today = 0
                consecutive_losses_today = 0
                halt_reason = None

            # Execute a signal generated on the previous completed candle.
            if pending_intent is not None and position is None and can_open(equity(float(row["open"]))):
                raw_entry = float(row["open"])
                intent = pending_intent if isinstance(pending_intent, OrderIntent) else OrderIntent(pending_intent)
                if intent.direction == CLOSE:
                    pending_intent = None
                else:
                    if intent.direction not in (BUY, SELL):
                        raise ValueError(f"Unknown signal: {intent.direction}")
                    direction = "LONG" if intent.direction == BUY else "SHORT"
                    entry = self._execution_price(raw_entry, direction, is_entry=True)
                    target_ref = (intent.metadata or {}).get("vwap_target")
                    target_crossed = (
                        target_ref is not None
                        and not (intent.metadata or {}).get("allow_target_extension", False)
                        and ((direction == "LONG" and float(target_ref) <= entry)
                             or (direction == "SHORT" and float(target_ref) >= entry))
                    )
                    structure = (intent.metadata or {}).get("structural_stop_price")
                    max_structure_distance = (intent.metadata or {}).get("max_structural_stop_distance")
                    structure_beyond_stop = (
                        structure is not None and max_structure_distance is not None and
                        ((direction == "LONG" and entry - float(structure) > float(max_structure_distance)) or
                         (direction == "SHORT" and float(structure) - entry > float(max_structure_distance)))
                    )
                    if target_crossed:
                        halt_log.append({"timestamp": ts, "reason": "entry_gapped_past_vwap_target",
                                         "entry_price": entry, "vwap_target": float(target_ref)})
                        strategy.on_entry_rejected(ts, "entry_gapped_past_vwap_target")
                        pending_intent = None
                    elif structure_beyond_stop:
                        halt_log.append({"timestamp": ts, "reason": "structure_beyond_fixed_stop",
                                         "entry_price": entry, "structural_stop_price": float(structure)})
                        strategy.on_entry_rejected(ts, "structure_beyond_fixed_stop")
                        pending_intent = None
                    else:
                        intent = self._validate_intent(intent, entry)
                        qty = self._position_size(balance, entry, intent.stop_loss, direction, intent.quantity)
                        if not np.isfinite(qty):
                            raise ValueError("Calculated quantity is invalid")
                        if qty <= 0:
                            halt_log.append({"timestamp": ts, "reason": "quantity_too_small",
                                             "entry_price": entry, "stop_loss": intent.stop_loss})
                            strategy.on_entry_rejected(ts, "quantity_too_small")
                            pending_intent = None
                        else:
                            entry_fee = self._commission(qty)
                            balance -= entry_fee
                            metadata = intent.metadata or {}
                            if metadata.get("entry_setup") == "failed_breakout_consolidation":
                                or_level = float(metadata["or_high_at_signal"] if direction == "LONG"
                                                 else metadata["or_low_at_signal"])
                                day_level = float(metadata["day_high_at_signal"] if direction == "LONG"
                                                  else metadata["day_low_at_signal"])
                                sign = 1 if direction == "LONG" else -1
                                or_distance = sign * (or_level - entry)
                                day_distance = sign * (day_level - entry)
                                target_distance = sign * (float(intent.take_profit) - entry)
                                metadata = {**metadata,
                                    "or_boundary_distance_points": or_distance,
                                    "day_extreme_distance_points": day_distance,
                                    "or_boundary_before_target": 0 < or_distance < target_distance,
                                    "day_extreme_before_target": 0 < day_distance < target_distance}
                            controls = metadata.get("orb_exit_controls")
                            position = Position(direction=direction, entry_time=ts, entry_price=entry,
                                quantity=qty, stop_loss=intent.stop_loss,
                                take_profit=intent.take_profit, entry_fee=entry_fee,
                                metadata=metadata if metadata.get("entry_setup") else None)
                            if controls:
                                managed_trade = {"controls": controls, "initial_stop": intent.stop_loss,
                                    "initial_target": intent.take_profit, "initial_quantity": qty,
                                    "gross": 0.0, "fees": entry_fee, "legs": [],
                                    "breakeven": False, "trailing": False,
                                    "speed_class": None, "partial_done": False,
                                    "highest": entry, "lowest": entry}
                                if controls["use_trailing_stop"] and controls["runner_exit_mode"] == "trail_only":
                                    position.take_profit = None
                            entry_log.append({"entry_time": ts, "direction": direction,
                                "entry_price": entry, "stop_loss": intent.stop_loss,
                                "take_profit": intent.take_profit, "quantity": qty,
                                "estimated_stop_risk": (abs(entry - self._execution_price(
                                    intent.stop_loss, direction, is_entry=False))
                                    * qty * self.config.contract_multiplier
                                    + 2 * self.config.commission
                                    + 2 * self.config.commission_per_contract * qty),
                                **metadata})
                            strategy.on_entry_filled(intent, ts)
                            pending_intent = None
            elif pending_intent is not None and position is None and halt_reason:
                halt_log.append({"timestamp": ts, "reason": halt_reason})
                strategy.on_entry_rejected(ts, halt_reason)
                pending_intent = None

            # A CLOSE signal generated on the prior bar executes at this bar's open.
            if pending_intent is not None and position is not None:
                intent = self._validate_intent(pending_intent, float(row["open"]))
                if intent.direction == CLOSE:
                    close_position(float(row["open"]), ts, "strategy_close")
                    pending_intent = None

            if position is not None and pending_partial is not None:
                if managed_trade is not None:
                    gap_stop = (float(row["open"]) <= position.stop_loss if position.direction == "LONG"
                                else float(row["open"]) >= position.stop_loss)
                    if gap_stop:
                        close_position(float(row["open"]), ts, "stop_gap_before_partial")
                    elif pending_partial >= position.quantity:
                        close_position(float(row["open"]), ts, "slow_milestone_full")
                    else:
                        partial_close(float(row["open"]), ts, pending_partial)
                pending_partial = None

            # Manage an existing position using this candle's OHLC.
            if position is not None:
                stop_hit = False
                target_hit = False

                if position.direction == "LONG":
                    stop_hit = position.stop_loss is not None and row["low"] <= position.stop_loss
                    target_hit = position.take_profit is not None and row["high"] >= position.take_profit
                else:
                    stop_hit = position.stop_loss is not None and row["high"] >= position.stop_loss
                    target_hit = position.take_profit is not None and row["low"] <= position.take_profit

                if stop_hit and target_hit:
                    # OHLC does not tell us which price was touched first.
                    # Conservative default: assume the stop was hit first.
                    if self.config.conservative_intrabar:
                        raw_stop = (min(float(row["open"]), position.stop_loss) if managed_trade and position.direction == "LONG"
                                    else max(float(row["open"]), position.stop_loss) if managed_trade else position.stop_loss)
                        close_position(raw_stop, ts, "stop_and_target_same_bar_conservative")
                    else:
                        close_position(position.take_profit, ts, "stop_and_target_same_bar_target_first")
                elif stop_hit:
                    raw_stop = (min(float(row["open"]), position.stop_loss) if managed_trade and position.direction == "LONG"
                                else max(float(row["open"]), position.stop_loss) if managed_trade else position.stop_loss)
                    close_position(raw_stop, ts, "stop_loss")
                elif target_hit:
                    close_position(position.take_profit, ts, "take_profit")

            # Evaluate management after the bar's original stop/target. New stops and
            # partial market orders only become effective on the following bar.
            if position is not None and managed_trade is not None:
                ctl = managed_trade["controls"]
                sign = 1 if position.direction == "LONG" else -1
                favorable = float(row["high"] if sign == 1 else row["low"])
                managed_trade["highest"] = max(managed_trade["highest"], float(row["high"]))
                managed_trade["lowest"] = min(managed_trade["lowest"], float(row["low"]))
                excursion = sign * (favorable - position.entry_price)
                initial_r = abs(position.entry_price - managed_trade["initial_stop"])
                target_distance = abs(managed_trade["initial_target"] - position.entry_price)
                if ctl["use_speed_exit"] and managed_trade["speed_class"] is None:
                    threshold = (ctl["speed_milestone_value"] if ctl["speed_milestone_mode"] == "points"
                                 else ctl["speed_milestone_value"] * initial_r)
                    elapsed = (ts - position.entry_time).total_seconds() / 60 + 1
                    if excursion >= threshold:
                        if elapsed <= ctl["speed_window_minutes"]:
                            managed_trade["speed_class"] = "fast"
                        else:
                            managed_trade["speed_class"] = "slow"
                            fraction = ctl["slow_exit_fraction"]
                            partial = (floor(managed_trade["initial_quantity"] * fraction)
                                       if self.config.integer_quantity else managed_trade["initial_quantity"] * fraction)
                            if partial >= managed_trade["initial_quantity"]:
                                pending_partial = position.quantity
                            elif partial > 0:
                                pending_partial = partial
                    elif elapsed > ctl["speed_window_minutes"]:
                        managed_trade["speed_class"] = "slow_pending_milestone"
                elif ctl["use_speed_exit"] and managed_trade["speed_class"] == "slow_pending_milestone":
                    threshold = (ctl["speed_milestone_value"] if ctl["speed_milestone_mode"] == "points"
                                 else ctl["speed_milestone_value"] * initial_r)
                    if excursion >= threshold:
                        managed_trade["speed_class"] = "slow"
                        fraction = ctl["slow_exit_fraction"]
                        partial = (floor(managed_trade["initial_quantity"] * fraction)
                                   if self.config.integer_quantity else managed_trade["initial_quantity"] * fraction)
                        if partial >= managed_trade["initial_quantity"]:
                            pending_partial = position.quantity
                        elif partial > 0:
                            pending_partial = partial
                if position is not None and ctl["use_breakeven"] and not managed_trade["breakeven"]:
                    threshold = (ctl["breakeven_trigger_value"] * target_distance
                                 if ctl["breakeven_trigger_mode"] == "target_fraction"
                                 else ctl["breakeven_trigger_value"] * initial_r)
                    if excursion >= threshold:
                        position.stop_loss = (max(position.stop_loss, position.entry_price) if sign == 1
                                              else min(position.stop_loss, position.entry_price))
                        managed_trade["breakeven"] = True
                if position is not None and ctl["use_trailing_stop"] and excursion >= ctl["trailing_activation_r"] * initial_r:
                    atr = strategy._value(strategy._trailing_atr, ts)
                    if np.isfinite(atr) and atr > 0:
                        raw = ((managed_trade["highest"] - ctl["trailing_atr_multiple"] * atr)
                               if sign == 1 else (managed_trade["lowest"] + ctl["trailing_atr_multiple"] * atr))
                        tick = ctl["tick_size"]
                        candidate = (floor(raw / tick) * tick if sign == 1 else -floor(-raw / tick) * tick)
                        position.stop_loss = (max(position.stop_loss, candidate) if sign == 1
                                              else min(position.stop_loss, candidate))
                        managed_trade["trailing"] = True

            # Mark equity at the candle close.
            eq = equity(float(row["close"]))
            peak_equity = max(peak_equity, eq)
            equity_records.append((ts, eq))

            # Generate today's signal AFTER execution/marking decisions.
            # Therefore the signal can only use data available through bar i,
            # and it cannot execute until bar i+1. Strategies are called while
            # a position is open so they can explicitly return CLOSE.
            if i < len(df) - 1 and halt_reason is None:
                signal = strategy.on_bar(df, i)
                if signal not in (None, NONE):
                    intent = signal if isinstance(signal, (str, OrderIntent)) else OrderIntent(signal)
                    if position is None:
                        pending_intent = intent
                    elif isinstance(intent, str) and intent == CLOSE:
                        pending_intent = intent
                    elif isinstance(intent, OrderIntent) and intent.direction == CLOSE:
                        pending_intent = intent

            # Risk checks also inspect the worst intrabar mark available from
            # OHLC. This is deliberately conservative: a long is marked at
            # the candle low and a short at the candle high when still open.
            # Thus a loss limit cannot be hidden by a recovery before the close.
            if position is not None:
                worst_mark = float(row["low"] if position.direction == "LONG" else row["high"])
                risk_eq = equity(worst_mark)
            else:
                risk_eq = balance
            if not can_open(risk_eq):
                halt_log.append({"timestamp": ts, "reason": halt_reason})

        if position is not None and self.config.close_open_position_at_end:
            close_position(float(df.iloc[-1]["close"]), df.iloc[-1]["timestamp"], "end_of_data")
        strategy.on_end()

        equity_curve = pd.Series(
            [v for _, v in equity_records],
            index=pd.Index([t for t, _ in equity_records], name="timestamp"),
            name="equity",
        )
        drawdown = equity_curve.cummax() - equity_curve
        trade_df = pd.DataFrame(trades)
        metrics = calculate_metrics(
            trade_df, equity_curve, periods_per_year=self.config.periods_per_year
        )
        result = BacktestResult(
            metrics=metrics,
            trades=trade_df,
            equity_curve=equity_curve,
            drawdown=drawdown,
            price_data=df,
            strategy_name=strategy.name or strategy.__class__.__name__,
        )
        result.halt_log = pd.DataFrame(halt_log)
        result.entry_log = pd.DataFrame(entry_log)
        result.regime_log = pd.DataFrame(getattr(strategy, "regime_log", []))
        result.open_position = position
        return result
