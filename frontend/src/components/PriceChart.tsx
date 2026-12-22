import { useEffect, useMemo, useRef, useState } from "react";
import {
  CandlestickSeries, ColorType, CrosshairMode, HistogramSeries, LineSeries, LineStyle, createChart, createSeriesMarkers,
  type IChartApi, type IPriceLine, type ISeriesApi, type ISeriesMarkersPluginApi, type SeriesMarker, type Time, type UTCTimestamp,
} from "lightweight-charts";
import { formatTimezoneLabel, type Bar, type Trade } from "@/lib/api";

const up = "#37c7a2";
const down = "#ee7975";
const layerColors: Record<string, string> = {
  vwap: "#e5ba6b", ema: "#80a8ff", or_high: "#63c5ef", or_low: "#63c5ef",
  upper_band: "#b592f1", lower_band: "#b592f1", range_high: "#8eafbe", range_low: "#8eafbe",
};
type Layer = { timestamp: string; bar_index: number; [key: string]: string | number | null };
type HudInfo = {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  layers: Array<{ key: string; value: number; color: string }>;
};

const timeOf = (iso: string) => Math.floor(new Date(iso).getTime() / 1000) as UTCTimestamp;
const formatTime = (time: number, timeZone = "America/New_York") => {
  try {
    return new Intl.DateTimeFormat("en-US", {
      timeZone, month: "short", day: "numeric",
      hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    }).format(new Date(time * 1000));
  } catch {
    return new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York", month: "short", day: "numeric",
      hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    }).format(new Date(time * 1000));
  }
};

function nearestBar(times: number[], time: number): UTCTimestamp | null {
  let low = 0;
  let high = times.length;
  while (low < high) {
    const mid = (low + high) >>> 1;
    if (times[mid] < time) low = mid + 1;
    else high = mid;
  }
  const candidates = [times[low - 1], times[low]].filter((value) => value !== undefined);
  if (!candidates.length) return null;
  const nearest = candidates.reduce((a, b) => Math.abs(a - time) <= Math.abs(b - time) ? a : b);
  return Math.abs(nearest - time) <= 300 ? nearest as UTCTimestamp : null;
}

export function PriceChart({
  bars,
  trades,
  selected,
  layers,
  visibleLayers,
  hasMoreLeft = false,
  loadingEarlier = false,
  onNeedEarlierBars,
  resetFitKey = "",
  timeZone = "America/New_York",
}: {
  bars: Bar[];
  trades: Trade[];
  selected: Trade | null;
  layers: Layer[];
  visibleLayers: string[];
  hasMoreLeft?: boolean;
  loadingEarlier?: boolean;
  onNeedEarlierBars?: () => void;
  resetFitKey?: string;
  timeZone?: string;
}) {
  const container = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const candles = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volume = useRef<ISeriesApi<"Histogram"> | null>(null);
  const markers = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const priceLines = useRef<IPriceLine[]>([]);
  const layerSeries = useRef<Record<string, ISeriesApi<"Line">>>({});

  const prevFitKeyRef = useRef<string>("");
  const prevFirstTimeRef = useRef<number | null>(null);
  const prevBarCountRef = useRef<number>(0);

  const hasMoreLeftRef = useRef(hasMoreLeft);
  const loadingEarlierRef = useRef(loadingEarlier);
  const onNeedEarlierRef = useRef(onNeedEarlierBars);
  hasMoreLeftRef.current = hasMoreLeft;
  loadingEarlierRef.current = loadingEarlier;
  onNeedEarlierRef.current = onNeedEarlierBars;

  const barData = useMemo(() => bars.map((bar) => ({
    time: timeOf(bar.timestamp),
    open: bar.open,
    high: bar.high,
    low: bar.low,
    close: bar.close,
    volume: bar.volume,
  })), [bars]);

  const layerByTime = useMemo(() => new Map(layers.map((row) => [timeOf(row.timestamp), row])), [layers]);
  const barByTime = useMemo(() => new Map(barData.map((bar) => [bar.time as number, bar])), [barData]);

  const barByTimeRef = useRef(barByTime);
  const layerByTimeRef = useRef(layerByTime);
  const visibleLayersRef = useRef(visibleLayers);
  const latestBarRef = useRef(barData[barData.length - 1] ?? null);
  barByTimeRef.current = barByTime;
  layerByTimeRef.current = layerByTime;
  visibleLayersRef.current = visibleLayers;
  latestBarRef.current = barData[barData.length - 1] ?? null;

  const [hoveredTime, setHoveredTime] = useState<number | null>(null);

  const hud: HudInfo | null = useMemo(() => {
    const target = (hoveredTime != null ? barByTime.get(hoveredTime) : undefined) ?? barData[barData.length - 1];
    if (!target) return null;
    const layerRow = layerByTime.get(target.time);
    const activeLayerValues = visibleLayers.flatMap((key) => {
      const val = layerRow?.[key];
      return typeof val === "number" && Number.isFinite(val)
        ? [{ key, value: val, color: layerColors[key] ?? "#c5ceda" }]
        : [];
    });
    return {
      time: target.time,
      open: target.open,
      high: target.high,
      low: target.low,
      close: target.close,
      volume: target.volume,
      layers: activeLayerValues,
    };
  }, [hoveredTime, barByTime, barData, layerByTime, visibleLayers]);

  useEffect(() => {
    if (!container.current) return;
    const instance = createChart(container.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "#101823" }, textColor: "#8c9aaa", fontFamily: "Inter, system-ui, sans-serif" },
      grid: { vertLines: { color: "#1c2835" }, horzLines: { color: "#1c2835" } },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: "#263545", scaleMargins: { top: 0.14, bottom: 0.08 } },
      timeScale: { borderColor: "#263545", timeVisible: true, secondsVisible: false,
        tickMarkFormatter: (time: Time) => typeof time === "number" ? formatTime(time, timeZone) : String(time) },
      localization: { timeFormatter: (time: Time) => typeof time === "number" ? formatTime(time, timeZone) : String(time) },
    });
    const candleSeries = instance.addSeries(CandlestickSeries, {
      upColor: up, downColor: down, borderUpColor: up, borderDownColor: down,
      wickUpColor: up, wickDownColor: down,
    }, 0);
    const volSeries = instance.addSeries(HistogramSeries, {
      priceFormat: { type: "volume" },
      priceLineVisible: false,
      lastValueVisible: false,
    }, 1);
    const panes = instance.panes();
    if (panes[0]) panes[0].setStretchFactor(0.8);
    if (panes[1]) panes[1].setStretchFactor(0.2);

    chart.current = instance;
    candles.current = candleSeries;
    volume.current = volSeries;
    markers.current = createSeriesMarkers(candleSeries, []);

    const onCrosshair = (param: { time?: Time }) => {
      setHoveredTime(typeof param.time === "number" ? param.time : null);
    };
    const onRangeChange = (logicalRange: { from: number; to: number } | null) => {
      if (!logicalRange) return;
      if (logicalRange.from < 25 && hasMoreLeftRef.current && !loadingEarlierRef.current) {
        onNeedEarlierRef.current?.();
      }
    };
    instance.subscribeCrosshairMove(onCrosshair);
    instance.timeScale().subscribeVisibleLogicalRangeChange(onRangeChange);

    return () => {
      instance.unsubscribeCrosshairMove(onCrosshair);
      instance.timeScale().unsubscribeVisibleLogicalRangeChange(onRangeChange);
      instance.remove();
      chart.current = null;
      candles.current = null;
      volume.current = null;
      markers.current = null;
      priceLines.current = [];
      layerSeries.current = {};
    };
  }, []);

  useEffect(() => {
    const series = candles.current;
    const volSeries = volume.current;
    const instance = chart.current;
    if (!series || !volSeries || !instance) return;

    const timeScale = instance.timeScale();
    const sameContext = prevFitKeyRef.current === resetFitKey;
    const prevRange = sameContext ? timeScale.getVisibleLogicalRange() : null;
    const newFirst = barData[0]?.time ?? null;
    const prepended = sameContext && prevFirstTimeRef.current != null && newFirst != null && newFirst < prevFirstTimeRef.current
      ? barData.length - prevBarCountRef.current
      : 0;

    series.setData(barData.map(({ time, open, high, low, close }) => ({ time, open, high, low, close })));
    volSeries.setData(barData.map(({ time, open, close, volume: vol }) => ({
      time,
      value: vol,
      color: close >= open ? "rgba(55, 199, 162, 0.45)" : "rgba(238, 121, 117, 0.45)",
    })));

    if (!sameContext) {
      prevFitKeyRef.current = resetFitKey;
      timeScale.fitContent();
    } else if (prepended > 0 && prevRange != null) {
      timeScale.setVisibleLogicalRange({
        from: prevRange.from + prepended,
        to: prevRange.to + prepended,
      });
    }
    prevFirstTimeRef.current = newFirst;
    prevBarCountRef.current = barData.length;
  }, [barData, resetFitKey]);

  useEffect(() => {
    const instance = chart.current;
    if (!instance) return;
    for (const [key, series] of Object.entries(layerSeries.current)) {
      if (!visibleLayers.includes(key)) {
        instance.removeSeries(series);
        delete layerSeries.current[key];
      }
    }
    for (const key of visibleLayers) {
      const series = layerSeries.current[key] ?? instance.addSeries(LineSeries, {
        color: layerColors[key] ?? "#c5ceda", lineWidth: 1,
        lineStyle: key.startsWith("or_") ? LineStyle.Dashed : LineStyle.Solid,
        priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
      }, 0);
      layerSeries.current[key] = series;
      series.setData(barData.map((bar) => {
        const value = layerByTime.get(bar.time)?.[key];
        return typeof value === "number" && Number.isFinite(value)
          ? { time: bar.time, value } : { time: bar.time };
      }));
    }
  }, [barData, layerByTime, visibleLayers]);

  useEffect(() => {
    const series = candles.current;
    if (!series || !markers.current) return;
    const times = barData.map((bar) => bar.time as number);
    const points: SeriesMarker<UTCTimestamp>[] = [];
    for (const trade of trades) {
      const active = selected?.trade_number === trade.trade_number;
      const entry = nearestBar(times, timeOf(trade.entry_time));
      const exit = nearestBar(times, timeOf(trade.exit_time));
      if (entry != null) points.push({ time: entry,
        position: trade.direction === "LONG" ? "belowBar" : "aboveBar",
        shape: trade.direction === "LONG" ? "arrowUp" : "arrowDown",
        color: active ? "#e5ba6b" : up, text: active ? `Entry #${trade.trade_number}` : "" });
      if (exit != null) points.push({ time: exit,
        position: trade.direction === "LONG" ? "aboveBar" : "belowBar",
        shape: "circle", color: active ? "#e5ba6b" : down,
        text: active ? `Exit #${trade.trade_number}` : "" });
    }
    points.sort((a, b) => Number(a.time) - Number(b.time));
    markers.current.setMarkers(points);
    for (const line of priceLines.current) series.removePriceLine(line);
    priceLines.current = [];
    if (selected) {
      for (const [price, color, title] of [
        [selected.entry_price, "#e5ba6b", "ENTRY"],
        [selected.stop_loss, down, "INITIAL STOP"],
        [selected.take_profit, up, "INITIAL TARGET"],
      ] as const) {
        if (typeof price === "number" && Number.isFinite(price)) {
          priceLines.current.push(series.createPriceLine({ price, color, lineWidth: 1,
            lineStyle: 2, axisLabelVisible: true, title }));
        }
      }
    }
  }, [barData, trades, selected]);

  useEffect(() => {
    chart.current?.applyOptions({
      timeScale: { tickMarkFormatter: (time: Time) => typeof time === "number" ? formatTime(time, timeZone) : String(time) },
      localization: { timeFormatter: (time: Time) => typeof time === "number" ? formatTime(time, timeZone) : String(time) },
    });
  }, [timeZone]);

  const change = hud ? hud.close - hud.open : 0;
  const changePct = hud && hud.open ? (change / hud.open) * 100 : 0;
  const tzShort = formatTimezoneLabel(timeZone).short;

  return <div className="relative h-[470px] w-full md:h-[590px]">
    {hud && (
      <div className="pointer-events-none absolute left-2 top-2 z-10 flex max-w-[calc(100%-80px)] flex-wrap items-center gap-x-3 gap-y-1 rounded border border-slate-800/90 bg-[#0b1018]/85 px-2.5 py-1 text-[11px] backdrop-blur-xs">
        <span className="font-medium text-slate-300">{formatTime(hud.time, timeZone)} {tzShort}</span>
        <span className="tabular-nums text-slate-400">O <strong className="font-medium text-slate-200">{hud.open.toFixed(2)}</strong></span>
        <span className="tabular-nums text-slate-400">H <strong className="font-medium text-slate-200">{hud.high.toFixed(2)}</strong></span>
        <span className="tabular-nums text-slate-400">L <strong className="font-medium text-slate-200">{hud.low.toFixed(2)}</strong></span>
        <span className="tabular-nums text-slate-400">C <strong className={change >= 0 ? "font-medium text-emerald-400" : "font-medium text-rose-400"}>{hud.close.toFixed(2)}</strong></span>
        <span className={`tabular-nums ${change >= 0 ? "text-emerald-400" : "text-rose-400"}`}>{change >= 0 ? "+" : ""}{changePct.toFixed(2)}%</span>
        <span className="tabular-nums text-slate-400">Vol <strong className="font-medium text-slate-200">{hud.volume.toLocaleString()}</strong></span>
        {hud.layers.map((layer) => (
          <span key={layer.key} className="tabular-nums" style={{ color: layer.color }}>
            {layer.key.replaceAll("_", " ")} {layer.value.toFixed(2)}
          </span>
        ))}
      </div>
    )}
    {loadingEarlier && (
      <div className="pointer-events-none absolute left-1/2 top-2 z-10 -translate-x-1/2 rounded border border-slate-700 bg-[#0b1018]/90 px-2.5 py-1 text-[11px] text-amber-300">
        Loading earlier bars…
      </div>
    )}
    <div ref={container} className="h-full w-full" aria-label="Candlestick chart with trade markers and volume" />
  </div>;
}
