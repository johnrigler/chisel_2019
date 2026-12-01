#!/usr/bin/env python3
"""Copy year-specific records from historical BSV portal snapshots.

Sources are immutable. Dry run by default; --apply writes filtered snapshots
and a manifest under metadata/bsv/portal/<year>/. No raw files are moved.
"""
import argparse
import datetime as dt
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TXID = re.compile(r"[0-9a-f]{64}")
UTC = dt.timezone.utc


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(obj, ensure_ascii=True, separators=(",", ":")) + "\n", encoding="utf-8")
    temp.replace(path)


def timestamp(row):
    summary = row.get("summary") or {}
    # Prefer explicit block timestamps; never use generatedAt or discovery dates.
    for obj in (summary, row):
        for key in ("blockTime", "blocktime", "block_time"):
            value = obj.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
                return value / 1000 if value > 1_000_000_000_000 else value
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    match = re.fullmatch(r"chisel_(\d{4})", ROOT.name, re.I)
    parser.add_argument("--year", type=int, default=int(match[1]) if match else 2019)
    parser.add_argument("--source", type=Path, default=ROOT / "chisel_data/bsv/index")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if match and args.year != int(match[1]):
        parser.error("year does not match this archive")
    if not 2009 <= args.year <= 9998:
        parser.error("invalid archive year")
    low = dt.datetime(args.year, 1, 1, tzinfo=UTC).timestamp()
    high = dt.datetime(args.year + 1, 1, 1, tzinfo=UTC).timestamp()
    source = args.source.resolve()
    target = ROOT / "metadata/bsv/portal" / str(args.year)
    files = sorted(source.glob("portal-*.json"))
    if not files:
        parser.error("no portal-*.json snapshots found in " + str(source))
    counts = Counter()
    years = Counter()
    unique = set()
    missing = set()
    snapshots = []
    errors = []
    for i, path in enumerate(files, 1):
        try:
            raw = path.read_bytes()
            document = json.loads(raw)
            rows = document if isinstance(document, list) else document.get("transactions")
            if not isinstance(rows, list):
                raise ValueError("expected transactions array")
            counts["sourceSnapshots"] += 1
            selected = []
            for row in rows:
                counts["sourceRecords"] += 1
                if not isinstance(row, dict):
                    counts["invalidRows"] += 1
                    continue
                t = timestamp(row)
                if t is None:
                    counts["undated"] += 1
                    continue
                try:
                    years[str(dt.datetime.fromtimestamp(t, UTC).year)] += 1
                except (ValueError, OverflowError, OSError):
                    counts["invalidRows"] += 1
                    continue
                if not low <= t < high:
                    continue
                summary = row.get("summary") or {}
                coin = str(row.get("coin") or summary.get("coin") or "bsv").lower()
                txid = str(row.get("txid") or summary.get("txid") or row.get("hash") or "").lower()
                if coin != "bsv" or not TXID.fullmatch(txid):
                    counts["invalidYearRecords"] += 1
                    continue
                unique.add(txid)
                row = dict(row)
                direct = ROOT / "data/transactions/bsv" / (txid + ".json")
                shard = direct.parent / txid[:2] / direct.name
                found = next((p for p in (direct, shard) if p.is_file()), None)
                if found:
                    row["localRawPath"] = found.relative_to(ROOT / "data").as_posix()
                else:
                    row.pop("localRawPath", None)
                    missing.add(txid)
                # Retain original source paths, titles, provenance, and payload metadata.
                # localRawPath is explicitly relative to this archive's data directory.
                selected.append(row)
            if selected:
                digest = hashlib.sha256(raw).hexdigest()
                name = "portal-" + digest + ".json"
                counts["matchingSnapshots"] += 1
                counts["matchingRecords"] += len(selected)
                snapshots.append({"source": path.name, "sourceSha256": digest,
                                  "path": name, "records": len(selected)})
                if args.apply:
                    write_json(target / name, {"version": 1, "year": args.year,
                               "sourceSnapshot": path.name, "sourceSha256": digest,
                               "transactions": selected})
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            errors.append({"file": path.name, "error": str(exc)})
        if i % 100 == 0:
            print(f"Scanned {i}/{len(files)} snapshots", flush=True)
    counts["uniqueTransactions"] = len(unique)
    counts["uniqueWithoutLocalRaw"] = len(missing)
    report = {"year": args.year, "counts": dict(counts),
              "sourceRecordYears": dict(sorted(years.items())), "errors": errors}
    print(json.dumps(report, indent=2))
    if errors or counts["invalidYearRecords"]:
        raise SystemExit("Review errors before moving staging data; no manifest written.")
    if args.apply:
        write_json(target / "manifest.json", {"schema": "chisel.portal-history/v1",
                   **report, "rawPathBase": "data/", "snapshots": snapshots})
        print("Wrote", target.relative_to(ROOT))
    else:
        print("Dry run. Use --apply to write the year-specific snapshots.")
    print("Original snapshots are unchanged. Do not delete staging until all years and undated records are accounted for.")


if __name__ == "__main__":
    main()
