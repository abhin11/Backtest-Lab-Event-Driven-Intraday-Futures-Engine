import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowDownRight, ArrowUpRight, Download, Maximize2, Minimize2, Search, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import { experimentPath, money, shortDate, type Trade } from "@/lib/api";

type TradeFilter = "all" | "wins" | "losses" | "long" | "short";

interface TradeLedgerProps {
  runId: string | null;
  hasExperiment: boolean;
  trades: Trade[];
  tradeTotal: number;
  selectedTrade: Trade | null;
  timeZone: string;
  tzShort: string;
  onSelectTrade: (trade: Trade) => void;
  onLoadMore: () => Promise<void> | void;
}

function formatPrice(value: number | null | undefined) {
  if (value == null || !Number.isFinite(value)) return "—";
  return Number(value.toFixed(4)).toString();
}

export function TradeLedger({
  runId,
  hasExperiment,
  trades,
  tradeTotal,
  selectedTrade,
  timeZone,
  tzShort,
  onSelectTrade,
  onLoadMore,
}: TradeLedgerProps) {
  const [expanded, setExpanded] = useState(false);
  const [filter, setFilter] = useState<TradeFilter>("all");
  const [query, setQuery] = useState("");
  const [loadingMore, setLoadingMore] = useState(false);
  const inlineScrollRef = useRef<HTMLDivElement>(null);
  const modalScrollRef = useRef<HTMLDivElement>(null);

  function scrollRowIntoContainer(container: HTMLDivElement | null, tradeNumber?: number | null) {
    if (!container || tradeNumber == null) return;
    const row = container.querySelector<HTMLElement>(`[data-trade-number="${tradeNumber}"]`);
    if (!row) return;
    const cRect = container.getBoundingClientRect();
    const rRect = row.getBoundingClientRect();
    const rowTop = rRect.top - cRect.top + container.scrollTop;
    const rowBottom = rowTop + rRect.height;
    if (rowTop >= container.scrollTop + 40 && rowBottom <= container.scrollTop + container.clientHeight) return;
    container.scrollTop = Math.max(0, rowTop - container.clientHeight / 2 + rRect.height / 2);
  }

  useEffect(() => {
    if (!expanded) {
      requestAnimationFrame(() => scrollRowIntoContainer(inlineScrollRef.current, selectedTrade?.trade_number));
      return;
    }
    requestAnimationFrame(() => scrollRowIntoContainer(modalScrollRef.current, selectedTrade?.trade_number));
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.stopImmediatePropagation();
        setExpanded(false);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [expanded, selectedTrade]);

  const filteredTrades = useMemo(() => {
    if (!expanded) return trades;
    const q = query.trim().toLowerCase();
    return trades.filter((t) => {
      if (filter === "wins" && t.net_pnl <= 0) return false;
      if (filter === "losses" && t.net_pnl >= 0) return false;
      if (filter === "long" && t.direction !== "LONG") return false;
      if (filter === "short" && t.direction !== "SHORT") return false;
      if (!q) return true;
      return `${t.trade_number} ${t.direction} ${t.exit_reason} ${shortDate(t.entry_time, timeZone)}`.toLowerCase().includes(q);
    });
  }, [expanded, trades, filter, query, timeZone]);

  async function handleLoadMore() {
    setLoadingMore(true);
    try {
      await onLoadMore();
    } finally {
      setLoadingMore(false);
    }
  }

  function handleRowClick(trade: Trade) {
    onSelectTrade(trade);
    if (expanded) setExpanded(false);
  }

  const headerActions = (
    <div className="flex flex-wrap items-center gap-2">
      {runId && hasExperiment && (
        <Button asChild variant="secondary" size="sm">
          <a href={`${experimentPath(runId)}/export/trades`} download>
            <Download size={13} />
            Export CSV
          </a>
        </Button>
      )}
      <Button
        variant="secondary"
        size="sm"
        title={expanded ? "Exit full screen (Esc)" : "Expand trade ledger"}
        aria-label={expanded ? "Exit full screen" : "Expand trade ledger"}
        onClick={() => setExpanded((open) => !open)}
      >
        {expanded ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
        <span>{expanded ? "Close" : "Expand"}</span>
      </Button>
    </div>
  );

  const tableBlock = (fullScreen: boolean) => {
    const list = fullScreen ? filteredTrades : trades;
    return (
      <>
        <div
          ref={fullScreen ? modalScrollRef : inlineScrollRef}
          className={cn("overflow-auto", fullScreen ? "min-h-0 flex-1" : "max-h-[430px]")}
        >
          <table className="w-full min-w-[790px] text-left text-[13px]">
            <thead className="sticky top-0 z-10 bg-[#15202e] text-[11px] uppercase tracking-wider text-slate-400">
              <tr>
                <th className="px-5 py-2.5">#</th>
                <th className="px-3 py-2.5">Entry ({tzShort})</th>
                {fullScreen && <th className="px-3 py-2.5">Exit ({tzShort})</th>}
                <th className="px-3 py-2.5">Side</th>
                <th className="px-3 py-2.5">Entry</th>
                <th className="px-3 py-2.5">Exit</th>
                {fullScreen && <th className="px-3 py-2.5">Stop</th>}
                <th className="px-3 py-2.5">Qty</th>
                <th className="px-3 py-2.5">Reason</th>
                {fullScreen && <th className="px-3 py-2.5 text-right">R</th>}
                <th className="px-5 py-2.5 text-right">Net P&amp;L</th>
              </tr>
            </thead>
            <tbody>
              {list.map((trade) => {
                const active = selectedTrade?.trade_number === trade.trade_number;
                const rVal = typeof trade.r_multiple === "number" ? trade.r_multiple : null;
                return (
                  <tr
                    key={trade.trade_number}
                    data-trade-number={trade.trade_number}
                    onClick={() => handleRowClick(trade)}
                    className={cn(
                      "cursor-pointer border-t border-slate-800/60 transition-colors hover:bg-slate-800/50",
                      active && "bg-amber-400/10",
                    )}
                  >
                    <td className="px-5 py-2 text-slate-500 tabular-nums">{trade.trade_number}</td>
                    <td className="px-3 py-2 whitespace-nowrap text-slate-300 tabular-nums">{shortDate(trade.entry_time, timeZone)}</td>
                    {fullScreen && (
                      <td className="px-3 py-2 whitespace-nowrap text-slate-400 tabular-nums">{shortDate(trade.exit_time, timeZone)}</td>
                    )}
                    <td className="px-3 py-2">
                      <span className={cn("inline-flex items-center gap-1 font-medium", trade.direction === "LONG" ? "text-emerald-400" : "text-rose-400")}>
                        {trade.direction === "LONG" ? <ArrowUpRight size={13} /> : <ArrowDownRight size={13} />}
                        {trade.direction}
                      </span>
                    </td>
                    <td className="px-3 py-2 tabular-nums text-slate-200">{formatPrice(trade.entry_price)}</td>
                    <td className="px-3 py-2 tabular-nums text-slate-200">{formatPrice(trade.exit_price)}</td>
                    {fullScreen && <td className="px-3 py-2 tabular-nums text-slate-500">{formatPrice(trade.stop_loss)}</td>}
                    <td className="px-3 py-2 tabular-nums text-slate-300">{trade.quantity}</td>
                    <td className="px-3 py-2 text-slate-400">{trade.exit_reason}</td>
                    {fullScreen && (
                      <td className={cn("px-3 py-2 text-right tabular-nums", rVal == null ? "text-slate-500" : rVal >= 0 ? "text-emerald-400" : "text-rose-400")}>
                        {rVal == null ? "—" : `${rVal >= 0 ? "+" : ""}${rVal.toFixed(2)}R`}
                      </td>
                    )}
                    <td className={cn("px-5 py-2 text-right font-medium tabular-nums", trade.net_pnl >= 0 ? "text-emerald-400" : "text-rose-400")}>
                      {money(trade.net_pnl)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {hasExperiment && list.length === 0 && (
            <div className="p-8 text-center text-sm text-slate-500">
              {trades.length === 0 ? "This run has no trades." : "No loaded trades match these filters."}
            </div>
          )}
        </div>

        {(trades.length < tradeTotal || fullScreen) && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 px-5 py-2.5 text-xs text-slate-500">
            <span>
              {fullScreen
                ? `Showing ${list.length.toLocaleString()} of ${trades.length.toLocaleString()} loaded (${tradeTotal.toLocaleString()} total) · Click any row to focus chart`
                : `Showing ${trades.length.toLocaleString()} of ${tradeTotal.toLocaleString()} trades`}
            </span>
            {trades.length < tradeTotal && (
              <Button variant="secondary" size="sm" disabled={loadingMore} onClick={handleLoadMore}>
                {loadingMore ? "Loading…" : `Load more (${Math.min(500, tradeTotal - trades.length)})`}
              </Button>
            )}
          </div>
        )}
      </>
    );
  };

  return (
    <>
      <Card className="mt-5 overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 px-5 py-3.5">
          <div>
            <h2 className="font-semibold text-white">Trade ledger</h2>
            <p className="mt-0.5 text-xs text-slate-500">Engine records · {tradeTotal.toLocaleString()} trades</p>
          </div>
          {headerActions}
        </div>
        {tableBlock(false)}
      </Card>

      {expanded && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Trade ledger full screen"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-3 backdrop-blur-xs sm:p-5"
          onClick={(e) => {
            if (e.target === e.currentTarget) setExpanded(false);
          }}
        >
          <div className="flex h-full w-full max-w-[1600px] flex-col overflow-hidden rounded-xl border border-slate-700/80 bg-[#0d141e] shadow-2xl">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 px-5 py-3.5">
              <div>
                <h2 className="text-base font-semibold text-white">Trade ledger</h2>
                <p className="mt-0.5 text-xs text-slate-400">
                  Engine records · {tradeTotal.toLocaleString()} total trades · Times in {tzShort}
                </p>
              </div>
              {headerActions}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 bg-slate-900/40 px-5 py-2.5">
              <div className="flex flex-wrap gap-1.5 text-xs">
                {([
                  ["all", "All"],
                  ["wins", "Winners"],
                  ["losses", "Losers"],
                  ["long", "Long"],
                  ["short", "Short"],
                ] as const).map(([key, text]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setFilter(key)}
                    className={cn(
                      "rounded-md border px-2.5 py-1 font-medium transition-colors",
                      filter === key
                        ? "border-amber-400/40 bg-amber-400/15 text-amber-200"
                        : "border-slate-800 bg-slate-900/60 text-slate-400 hover:text-slate-200",
                    )}
                  >
                    {text}
                  </button>
                ))}
              </div>

              <label className="flex items-center gap-2 rounded-md border border-slate-800 bg-slate-900/80 px-2.5 py-1 text-slate-500 focus-within:border-amber-400/50">
                <Search size={13} />
                <input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Search #, reason, date…"
                  className="w-48 bg-transparent text-xs text-slate-200 outline-none placeholder:text-slate-600"
                />
                {query && (
                  <button type="button" onClick={() => setQuery("")} className="text-slate-500 hover:text-slate-200">
                    <X size={12} />
                  </button>
                )}
              </label>
            </div>

            {tableBlock(true)}
          </div>
        </div>
      )}
    </>
  );
}
