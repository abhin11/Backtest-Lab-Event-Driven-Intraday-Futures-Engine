"""Split recorded quarterly MES bars into exchange-local calendar months.

Rows are copied byte-for-byte from the source files. No price adjustment,
resampling, interpolation, or fabricated candles are applied.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
CONTRACT = re.compile(r"MES (?P<month>03|06|09|12)-(?P<year>\d{2})\.Last\.txt$")
NY = ZoneInfo("America/New_York")


def sort_key(path: Path) -> tuple[int, int]:
    match = CONTRACT.fullmatch(path.name)
    if match is None:
        raise ValueError(f"Unexpected contract name: {path.name}")
    return 2000 + int(match["year"]), int(match["month"])


def timestamp(line: str, source: Path, number: int) -> datetime:
    parts = line.rstrip("\r\n").split(";")
    if len(parts) != 6:
        raise ValueError(f"Malformed row in {source.name}:{number}")
    try:
        value = datetime.strptime(parts[0], "%Y%m%d %H%M%S").replace(tzinfo=timezone.utc)
        open_, high, low, close, volume = map(float, parts[1:])
    except ValueError as exc:
        raise ValueError(f"Invalid bar in {source.name}:{number}") from exc
    if not (low <= open_ <= high and low <= close <= high and volume >= 0):
        raise ValueError(f"Invalid OHLCV in {source.name}:{number}")
    return value


def create_monthly(input_dir: Path, *, output_dir: Path | None = None, replace: bool = False) -> dict:
    output_dir = output_dir or input_dir / "mes_monthly"
    sources = sorted(input_dir.glob("MES *.Last.txt"), key=sort_key)
    if not sources:
        raise FileNotFoundError(f"No quarterly MES files in {input_dir}")
    bounds = []
    for source in sources:
        first = last = None
        count = 0
        with source.open("r", encoding="utf-8") as stream:
            for number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                ts = timestamp(line, source, number)
                if last is not None and ts <= last:
                    raise ValueError(f"Non-increasing UTC timestamps in {source.name}:{number}")
                first = ts if first is None else first
                last = ts
                count += 1
        if last is None:
            raise ValueError(f"Empty source: {source.name}")
        bounds.append((source, first, last, count))

    for prior, following in zip(bounds, bounds[1:]):
        if following[1] > prior[2]:
            raise ValueError(f"No source overlap: {prior[0].name} -> {following[0].name}")
        if following[2] <= prior[2]:
            raise ValueError(f"No new timestamps: {following[0].name}")

    monthly: dict[str, list[tuple[datetime, str, str]]] = defaultdict(list)
    for index, (source, _first, _last, _count) in enumerate(bounds):
        cutoff = bounds[index - 1][2] if index else None
        with source.open("r", encoding="utf-8") as stream:
            for number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                ts = timestamp(line, source, number)
                if cutoff is not None and ts <= cutoff:
                    continue
                # Source timestamps mark bar close. Assign the bar to its ET
                # opening month, as the backtester does when loading TXT data.
                month = (ts - timedelta(minutes=1)).astimezone(NY).strftime("%b_%y").upper()
                monthly[month].append((ts, line.rstrip("\r\n"), source.name))

    targets = {key: output_dir / f"MES_{key}.txt" for key in monthly}
    existing = [path for path in targets.values() if path.exists()]
    manifest_path = output_dir / "MES_monthly_manifest.json"
    if (existing or manifest_path.exists()) and not replace:
        raise FileExistsError(f"Monthly output already exists; refusing overwrite: {existing[:3] or [manifest_path]}")

    output_dir.mkdir(parents=True, exist_ok=True)
    manifest = {"method": "Recorded quarterly lines, outgoing-contract-first overlap, ET bar-open month; no adjustment or fill", "months": []}
    for key, path in sorted(targets.items(), key=lambda item: datetime.strptime(item[0], "%b_%y")):
        rows = monthly[key]
        if any(a[0] >= b[0] for a, b in zip(rows, rows[1:])):
            raise ValueError(f"Non-increasing timestamps in {key}")
        content = "\n".join(line for _, line, _ in rows) + "\n"
        path.write_text(content, encoding="utf-8", newline="")
        local_dates = [(ts - timedelta(minutes=1)).astimezone(NY).date() for ts, _, _ in rows]
        source_counts = Counter(source for _, _, source in rows)
        gap_counts = Counter(int((b[0] - a[0]).total_seconds() // 60) for a, b in zip(rows, rows[1:]) if b[0] - a[0] > timedelta(minutes=1))
        manifest["months"].append({
            "file": path.name,
            "rows": len(rows),
            "first_bar_open_et": (rows[0][0] - timedelta(minutes=1)).astimezone(NY).isoformat(),
            "last_bar_open_et": (rows[-1][0] - timedelta(minutes=1)).astimezone(NY).isoformat(),
            "observed_et_dates": len(set(local_dates)),
            "source_rows": dict(source_counts),
            "utc_gaps_over_one_minute": sum(gap_counts.values()),
            "largest_utc_gap_minutes": max(gap_counts, default=1),
            "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
        })
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Create real MES monthly files from quarterly TXT sources")
    parser.add_argument("--input-dir", type=Path, default=ROOT / "input")
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--replace", action="store_true", help="Regenerate existing monthly files")
    args = parser.parse_args()
    output_dir = args.output_dir.resolve() if args.output_dir else args.input_dir.resolve() / "mes_monthly"
    report = create_monthly(args.input_dir.resolve(), output_dir=output_dir, replace=args.replace)
    print(f"Created {len(report['months'])} monthly files with {sum(m['rows'] for m in report['months']):,} recorded bars")
    print(f"Manifest: {output_dir / 'MES_monthly_manifest.json'}")


if __name__ == "__main__":
    main()
