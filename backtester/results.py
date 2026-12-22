from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go


class BacktestResult:
    def __init__(
        self,
        metrics,
        trades,
        equity_curve,
        drawdown,
        price_data=None,
        strategy_name="Strategy",
    ):
        self.metrics = metrics
        self.trades = trades
        self.equity_curve = equity_curve
        self.drawdown = drawdown
        self.price_data = price_data
        self.strategy_name = strategy_name
        self.regime_log = pd.DataFrame()

    def summary(self) -> pd.Series:
        return pd.Series(self.metrics, name=self.strategy_name)

    def save_trades(self, path):
        self.trades.to_csv(path, index=False)

    def daily_pnl(self) -> pd.DataFrame:
        if self.trades.empty:
            return pd.DataFrame(columns=["net_pnl", "trade_count", "cumulative_pnl"])
        daily = (
            self.trades.assign(date=pd.to_datetime(self.trades["exit_time"]).dt.date)
            .groupby("date")
            .agg(net_pnl=("net_pnl", "sum"), trade_count=("net_pnl", "size"))
        )
        daily["cumulative_pnl"] = daily["net_pnl"].cumsum()
        return daily

    def prop_firm_check(self, target_profit: float, max_drawdown: float) -> pd.Series:
        net_profit = float(self.metrics.get("net_profit", 0.0))
        observed_drawdown = float(self.metrics.get("max_drawdown", 0.0))
        return pd.Series({
            "target_profit": target_profit,
            "net_profit": net_profit,
            "target_reached": net_profit >= target_profit,
            "max_allowed_drawdown": max_drawdown,
            "observed_max_drawdown": observed_drawdown,
            "drawdown_survived": observed_drawdown <= max_drawdown,
            "passed_both": net_profit >= target_profit and observed_drawdown <= max_drawdown,
        })

    def plot(self, show_trades=True):
        return self.plot_interactive(show_trades=show_trades)

    def plot_interactive(
        self, show_trades=True, max_bars=8000, save_path=None,
        focus_trade_number=None,
    ):
        if self.price_data is None:
            raise ValueError("price_data is required to plot candles")
        if max_bars is not None and max_bars < 1:
            raise ValueError("max_bars must be positive or None")

        price_data = self.price_data
        if focus_trade_number is not None:
            if not 1 <= focus_trade_number <= len(self.trades):
                raise ValueError("focus_trade_number is outside the trade list")
            trade = self.trades.iloc[focus_trade_number - 1]
            start = pd.Timestamp(trade["entry_time"]) - pd.Timedelta(minutes=30)
            end = pd.Timestamp(trade["exit_time"]) + pd.Timedelta(minutes=30)
            timestamps = price_data["timestamp"]
            left = timestamps.searchsorted(start, side="left")
            right = timestamps.searchsorted(end, side="right")
            price_data = price_data.iloc[left:right]
            if price_data.empty:
                raise ValueError("the selected trade has no matching price bars")
        elif max_bars is not None and len(price_data) > max_bars:
            price_data = price_data.tail(max_bars)

        visible_trades = self._visible_trades(price_data) if show_trades else self.trades.iloc[:0]
        fig = go.Figure()

        self._add_candles(fig, price_data)
        if show_trades:
            self._add_trade_markers(fig, visible_trades)
            self._add_trade_paths(fig, visible_trades)

        fig.update_layout(
            template="plotly_white",
            title=(
                f"{self.strategy_name} | Trade inspector | "
                f"{len(visible_trades)} trades"
            ),
            height=820,
            hovermode="closest",
            dragmode="zoom",
            legend=dict(
                orientation="h",
                yanchor="bottom",
                y=1.02,
                xanchor="left",
                x=0,
            ),
            margin=dict(l=65, r=50, t=130, b=65),
            xaxis_rangeslider_visible=False,
            uirevision="backtest-chart",
        )
        if show_trades:
            self._add_trade_selector(fig, visible_trades, price_data)
        fig.update_yaxes(title_text="Price", fixedrange=False)
        fig.update_xaxes(
            title_text="New York time",
            showspikes=True,
            spikemode="across",
            spikesnap="cursor",
            spikedash="dot",
            spikethickness=1,
            rangeselector=dict(
                buttons=[
                    dict(count=1, label="1D", step="day", stepmode="backward"),
                    dict(count=5, label="5D", step="day", stepmode="backward"),
                    dict(step="all", label="All"),
                ]
            ),
        )

        if save_path is not None:
            fig.write_html(
                save_path,
                include_plotlyjs=True,
                full_html=True,
                config={
                    "displaylogo": False,
                    "responsive": True,
                    "scrollZoom": True,
                    "doubleClick": "reset+autosize",
                },
            )
        return fig

    def _add_candles(self, fig, price_data):
        fig.add_trace(
            go.Candlestick(
                x=price_data["timestamp"],
                open=price_data["open"],
                high=price_data["high"],
                low=price_data["low"],
                close=price_data["close"],
                name="Candles",
                increasing_line_color="#16a34a",
                decreasing_line_color="#dc2626",
                increasing_fillcolor="#dcfce7",
                decreasing_fillcolor="#fee2e2",
                # Candlestick already carries OHLC; a second invisible marker
                # trace doubled the bar count sent to the browser.
                hovertemplate=(
                    "<b>%{x|%Y-%m-%d %H:%M}</b><br>"
                    "Open: %{open:.2f}<br>"
                    "High: %{high:.2f}<br>"
                    "Low: %{low:.2f}<br>"
                    "Close: %{close:.2f}<extra></extra>"
                ),
            ),
        )

    def _add_trade_markers(self, fig, trades):
        if trades.empty:
            return

        longs = trades[trades.direction == "LONG"]
        shorts = trades[trades.direction == "SHORT"]

        if not longs.empty:
            fig.add_trace(
                go.Scatter(
                    x=longs["entry_time"],
                    y=longs["entry_price"],
                    mode="markers",
                    name="Buy Entry",
                    marker=dict(
                        symbol="triangle-up",
                        size=22,
                        color="#16a34a",
                        line=dict(color="white", width=1.5),
                    ),
                    customdata=longs[
                        ["trade_number", "quantity", "stop_loss", "take_profit", "net_pnl"]
                    ],
                    hovertemplate=(
                        "<b>Trade #%{customdata[0]} - BUY</b><br>"
                        "Time: %{x}<br>"
                        "Entry: %{y:.2f}<br>"
                        "Qty: %{customdata[1]:.2f}<br>"
                        "Stop: %{customdata[2]:.2f}<br>"
                        "Target: %{customdata[3]:.2f}<br>"
                        "Net PnL: %{customdata[4]:.2f}<extra></extra>"
                    ),
                ),
            )

        if not shorts.empty:
            fig.add_trace(
                go.Scatter(
                    x=shorts["entry_time"],
                    y=shorts["entry_price"],
                    mode="markers",
                    name="Sell Entry",
                    marker=dict(
                        symbol="triangle-down",
                        size=22,
                        color="#dc2626",
                        line=dict(color="white", width=1.5),
                    ),
                    customdata=shorts[
                        ["trade_number", "quantity", "stop_loss", "take_profit", "net_pnl"]
                    ],
                    hovertemplate=(
                        "<b>Trade #%{customdata[0]} - SELL</b><br>"
                        "Time: %{x}<br>"
                        "Entry: %{y:.2f}<br>"
                        "Qty: %{customdata[1]:.2f}<br>"
                        "Stop: %{customdata[2]:.2f}<br>"
                        "Target: %{customdata[3]:.2f}<br>"
                        "Net PnL: %{customdata[4]:.2f}<extra></extra>"
                    ),
                ),
            )

        fig.add_trace(
            go.Scatter(
                x=trades["exit_time"],
                y=trades["exit_price"],
                mode="markers",
                name="Exit",
                marker=dict(
                    symbol="diamond",
                    size=18,
                    color=["#16a34a" if pnl >= 0 else "#dc2626" for pnl in trades["net_pnl"]],
                    line=dict(color="white", width=1.5),
                ),
                customdata=trades[["trade_number", "exit_reason", "net_pnl", "r_multiple"]],
                hovertemplate=(
                    "<b>Trade #%{customdata[0]} - EXIT</b><br>"
                    "Time: %{x}<br>"
                    "Exit: %{y:.2f}<br>"
                    "Reason: %{customdata[1]}<br>"
                    "Net PnL: %{customdata[2]:.2f}<br>"
                    "R: %{customdata[3]:.2f}<extra></extra>"
                ),
            ),
        )

    def _add_trade_paths(self, fig, trades):
        if trades.empty:
            return
        # Two traces replace one path trace per trade. None separates segments.
        for profitable, color in ((True, "#16a34a"), (False, "#dc2626")):
            subset = trades[trades["net_pnl"].ge(0) == profitable]
            if subset.empty:
                continue
            x, y = [], []
            for trade in subset.itertuples(index=False):
                x.extend((trade.entry_time, trade.exit_time, None))
                y.extend((trade.entry_price, trade.exit_price, None))
            fig.add_trace(go.Scatter(
                x=x, y=y, mode="lines", name="Trade paths",
                showlegend=False, connectgaps=False,
                line=dict(color=color, width=2, dash="dot"), hoverinfo="skip",
            ))

    @staticmethod
    def _trade_shapes(trade):
        shapes = []
        for label, price, color in (
            ("STOP", trade.stop_loss, "#dc2626"),
            ("TARGET", trade.take_profit, "#16a34a"),
        ):
            if pd.isna(price):
                continue
            shapes.append(dict(
                type="line", xref="x", yref="y",
                x0=trade.entry_time, x1=trade.exit_time,
                y0=price, y1=price,
                line=dict(color=color, width=1, dash="dash"),
                label=dict(text=f"{label} {price:.2f}", textposition="end"),
            ))
        return shapes

    def _add_trade_selector(self, fig, trades, price_data):
        if trades.empty:
            return

        all_data_view = {"xaxis.autorange": True, "yaxis.autorange": True, "shapes": []}
        buttons = [
            dict(
                label=f"All trades ({len(trades)})",
                method="relayout",
                args=[all_data_view],
            )
        ]

        data_start = pd.Timestamp(price_data["timestamp"].iloc[0])
        data_end = pd.Timestamp(price_data["timestamp"].iloc[-1])
        padding = pd.Timedelta(minutes=30)
        trade_views = []

        for trade in trades.itertuples(index=False):
            start = max(data_start, pd.Timestamp(trade.entry_time) - padding)
            end = min(data_end, pd.Timestamp(trade.exit_time) + padding)
            relevant_prices = [trade.entry_price, trade.exit_price]
            if not pd.isna(trade.stop_loss):
                relevant_prices.append(trade.stop_loss)
            if not pd.isna(trade.take_profit):
                relevant_prices.append(trade.take_profit)
            price_low = min(relevant_prices)
            price_high = max(relevant_prices)
            price_padding = max((price_high - price_low) * 0.12, 2.0)
            view = {
                "xaxis.autorange": False,
                "xaxis.range": [start.isoformat(), end.isoformat()],
                "yaxis.autorange": False,
                "yaxis.range": [price_low - price_padding, price_high + price_padding],
                "shapes": self._trade_shapes(trade),
            }
            trade_views.append(view)
            pnl_sign = "+" if trade.net_pnl >= 0 else ""
            buttons.append(
                dict(
                    label=(
                        f"#{trade.trade_number:02d} {trade.direction} "
                        f"{pd.Timestamp(trade.entry_time):%b %d %H:%M} "
                        f"({pnl_sign}{trade.net_pnl:.2f})"
                    ),
                    method="relayout",
                    args=[view],
                )
            )

        fig.update_layout(
            updatemenus=[
                dict(
                    type="dropdown",
                    direction="down",
                    buttons=buttons,
                    active=1,
                    showactive=True,
                    x=1,
                    xanchor="right",
                    y=1.13,
                    yanchor="top",
                )
            ]
        )
        if trade_views:
            fig.update_layout(
                xaxis=dict(range=trade_views[0]["xaxis.range"], autorange=False),
                yaxis=dict(range=trade_views[0]["yaxis.range"], autorange=False),
                shapes=trade_views[0]["shapes"],
            )

    def _visible_series(self, series, price_data):
        start = price_data["timestamp"].iloc[0]
        end = price_data["timestamp"].iloc[-1]
        return series.loc[(series.index >= start) & (series.index <= end)]

    def _visible_trades(self, price_data):
        if self.trades.empty:
            return self.trades
        start = price_data["timestamp"].iloc[0]
        end = price_data["timestamp"].iloc[-1]
        positions = np.flatnonzero(
            (self.trades["entry_time"] >= start) & (self.trades["entry_time"] <= end)
        )
        trades = self.trades.iloc[positions].copy()
        trades["trade_number"] = positions + 1
        return trades


def compare_strategies(strategies, data, config):
    rows = []
    for strategy in strategies:
        from .engine import Backtester

        result = (
            Backtester(**config).run(strategy, data)
            if isinstance(config, dict)
            else Backtester(config=config).run(strategy, data)
        )
        m = result.metrics
        rows.append({
            "Strategy": strategy.name or strategy.__class__.__name__,
            "Net Profit": m["net_profit"],
            "Return %": m["total_return"] * 100,
            "Max Drawdown %": m["max_drawdown_pct"] * 100,
            "Profit Factor": m["profit_factor"],
            "Win Rate": m["win_rate"] * 100,
            "Number of Trades": m["number_of_trades"],
            "Sharpe": m["sharpe"],
            "Expectancy": m["expectancy"],
            "Average R": m["average_r"],
        })
    return pd.DataFrame(rows)
