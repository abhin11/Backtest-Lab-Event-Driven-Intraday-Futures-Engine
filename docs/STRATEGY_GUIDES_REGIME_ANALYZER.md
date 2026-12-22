# Opening market regime analyzer

The `regime_analyzer` is an analysis-only component. It never submits an order, opens a position, or activates the ORB or mean-reversion strategy. Its output is one snapshot per session at 10:00 ET, calculated from the 30 completed 1-minute candles from 09:30 through 09:59.

The analyzer requires 1-minute data in New York time. Five-minute data cannot reproduce the one-minute directional path or VWAP crossing count accurately.

## Values reported at 10:00 ET

- `or_high`, `or_low`, `or_size`: boundaries and size of the completed opening range.
- `median_prior_or`: median opening-range size from the previous 20 valid sessions.
- `or_expansion`: current OR size divided by the prior-20 median.
- `opening_displacement`: absolute distance from the 09:30 open to the 09:59 close.
- `opening_path_travel`: sum of all absolute one-minute price movements.
- `efficiency`: displacement divided by path travel.
- `opening_volume`, `median_prior_volume`, `opening_rvol`: current opening volume, its prior-20 median, and their ratio.
- `vwap_0945`, `vwap_1000`: opening VWAP after 15 and 30 completed bars.
- `atr_5m_14`: 5-minute ATR(14) available at classification time.
- `vwap_slope_score`: absolute VWAP change divided by ATR.
- `close_location`: location of the opening close inside the OR, from zero at the low to one at the high.
- `vwap_crossings`: number of one-minute close-side changes around VWAP.
- Six `_pass` columns: the raw pass/fail state of every directional score condition.
- `volatile_chop_flag` and `mean_reversion_flag`: whether the special regime definitions were met.
- `directional_score`: number of enabled directional conditions that passed.
- `regime` and `interpretation`: a readable summary; they do not trigger a trade.

## Example

Suppose at 10:00:

- OR size = 22 points and prior median OR = 18 points, so OR expansion is `22 / 18 = 1.22`.
- Opening displacement = 15 points and path travel = 24 points, so efficiency is `15 / 24 = 0.625`.
- Opening volume = 72,000 and prior median volume = 60,000, so RVOL is `1.20`.
- VWAP moves 2.0 points while 5-minute ATR is 5.0 points, so slope score is `0.40`.
- Close location is `0.88` and price crossed VWAP once.

All six directional conditions pass, producing a directional score of 6 and the label `directional_expansion`. The analyzer records that label and the values above, but takes no action.

## Causality and warm-up

Only previous sessions are used in the two median calculations. Today's values are appended after today's snapshot has been calculated. Therefore the first 20 sessions are labelled `history_warmup`; raw same-day factors remain visible, while normalized factors that require history are blank.

## Running it

```powershell
python main.py --config configs\regime_analyzer.yaml
```

The complete CLI output is written to `output/regime_log.csv`. In Backtest Lab,
select **New backtest → Opening Market Regime Analyzer**. Its completed
opening snapshots and factors appear in the saved run's regime analysis panel.

## Configuration reference

| Parameter | Default | Meaning and tuning effect |
|---|---:|---|
| `session_start` | `09:30` | Start of the measured regular session. |
| `classification_time` | `10:00` | Snapshot time; only completed bars before this time are measured. |
| `session_end` | `16:00` | End of the analysis session. |
| `history_sessions` | `20` | Prior sessions used for OR and volume medians. Larger values are steadier but slower to adapt. |
| `or_expansion_threshold` | `1.10` | Minimum normalized OR size for the directional score. |
| `exceptional_or_threshold` | `1.20` | OR expansion threshold used by the volatile-chop override. |
| `directional_efficiency_threshold` | `0.55` | Minimum path efficiency for a directional point. |
| `choppy_efficiency_threshold` | `0.30` | Maximum efficiency allowed by choppy/mean-reversion classification. |
| `rvol_threshold` | `1.10` | Minimum opening relative volume for a directional point. |
| `vwap_slope_trend_threshold` | `0.25` | Minimum ATR-normalized VWAP slope for a directional point. |
| `vwap_slope_flat_threshold` | `0.10` | Maximum slope allowed by the flat-VWAP choppy test. |
| `close_location_high` | `0.80` | Close at or above this OR location counts as near the high. |
| `close_location_low` | `0.20` | Close at or below this OR location counts as near the low. |
| `directional_crossings_max` | `1` | Maximum VWAP crossings for a directional point. |
| `choppy_crossings_min` | `3` | Minimum VWAP crossings for the choppy test. |
| `directional_score_min` | `4` | Enabled directional points required for directional expansion. |
| `atr_period` | `14` | Number of completed 5-minute bars used by the VWAP-slope normalization. |

### Independent switches

The six directional score components are `use_or_expansion_score`, `use_efficiency_score`, `use_rvol_score`, `use_vwap_slope_score`, `use_close_location_score`, and `use_vwap_crossings_score`. The mean-reversion tests are independently controlled by `use_mean_efficiency_filter`, `use_mean_vwap_slope_filter`, and `use_mean_crossings_filter`. `use_volatile_chop_override` controls only the high-volatility/low-efficiency override. A disabled score is removed from consideration; it does not automatically pass or alter another calculation.
