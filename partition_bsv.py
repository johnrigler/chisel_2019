#!/usr/bin/env python3
"""Partition staged BSV raw JSON into registered Chisel UTC-year roots.

Dry run by default; --apply copies exact bytes, --move removes a source
only after verifying the destination. No Git operations or catalog rebuilds.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile

ROOT = Path(__file__).resolve().parent
TXID = re.compile(r"[a-f0-9]{64}")


def identity_and_year(value):
    if not isinstance(value, dict):
        raise ValueError("not a JSON object")
    objects = [value]
    for key in ("tx", "raw", "transaction", "summary"):
        if isinstance(value.get(key), dict):
            objects.append(value[key])
    ids = {str(obj[k]).lower() for obj in objects for k in ("txid", "hash", "tx_hash")
           if k in obj and TXID.fullmatch(str(obj[k]).lower())}
    if len(ids) != 1:
        raise ValueError("missing or conflicting transaction identity")
    # Explicit block timestamps take precedence over generic time fields.
    times = [obj[k] for obj in objects for k in ("blocktime", "blockTime", "block_time")
             if obj.get(k)]
    if not times:
        times = [obj["time"] for obj in objects if obj.get("time")]
    years = set()
    for t in times:
        if not isinstance(t, (int, float)) or isinstance(t, bool) or t <= 0:
            raise ValueError("invalid timestamp")
        if t > 1_000_000_000_000:
            t /= 1000
        years.add(datetime.fromtimestamp(t, timezone.utc).year)
    if len(years) != 1:
        raise ValueError("missing or conflicting UTC year")
    year = years.pop()
    if not 2009 <= year <= 9998:
        raise ValueError("invalid UTC year")
    return ids.pop(), year


def registered_roots(config, years):
    roots = json.loads(config.read_text())["roots"]
    result = {}
    for year in years:
        name = "chisel_" + str(year)
        matches = [v for k, v in roots.items() if k.lower() == name]
        if len(matches) != 1:
            raise ValueError("Register exactly one root named " + name)
        root = Path(matches[0]).expanduser().resolve(strict=True)
        if not root.is_dir() or not (root / ".git").exists():
            raise ValueError("Not a Git checkout: " + str(root))
        result[year] = root
    if len(set(result.values())) != len(result):
        raise ValueError("Multiple years use the same registered directory")
    return result


def save_exact(target, raw):
    target.parent.mkdir(parents=True, exist_ok=True)
    # Atomic no-overwrite installation, even if another process writes first.
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
        temp = Path(tmp.name)
        try:
            tmp.write(raw)
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp.close()
            os.link(temp, target)
        finally:
            temp.unlink(missing_ok=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", nargs="?", type=Path,
                   default=ROOT / "mogwai/bsv-daemon/public/transactions")
    p.add_argument("--config", type=Path,
                   default=Path.home() / ".config/fileproxy/config.json")
    p.add_argument("--years", nargs="+", type=int, default=[2022, 2026])
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="copy without deleting source")
    mode.add_argument("--move", action="store_true", help="copy, verify, then remove source")
    a = p.parse_args()
    try:
        source = a.source.expanduser().resolve(strict=True)
        targets = registered_roots(a.config.expanduser(), set(a.years))
        if not source.is_dir():
            raise ValueError("Source must be a directory")
        if any(source.is_relative_to(r) or r.is_relative_to(source)
               for r in targets.values()):
            raise ValueError("Source and destination archives must not overlap")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        p.error(str(exc))
    counts = Counter()
    years = Counter()
    samples = []
    for path in source.rglob("*.json"):
        if path.is_symlink() or not path.is_file():
            continue
        counts["examined"] += 1
        try:
            raw = path.read_bytes()
            txid, year = identity_and_year(json.loads(raw))
            if TXID.fullmatch(path.stem.lower()) and path.stem.lower() != txid:
                raise ValueError("filename and transaction ID differ")
        except (OSError, ValueError, TypeError, OverflowError) as exc:
            counts["unclassified"] += 1
            if len(samples) < 20:
                samples.append({"path": str(path), "error": str(exc)})
            continue
        years[year] += 1
        if year not in targets:
            counts["other_year"] += 1
            continue
        root = targets[year]
        base = root / "data/transactions/bsv"
        target = base / txid[:2] / (txid + ".json")
        direct = base / (txid + ".json")
        try:
            if not target.resolve().is_relative_to(root) or not direct.resolve().is_relative_to(root):
                raise ValueError("destination escapes archive")
            existing = [x for x in (direct, target) if x.exists() or x.is_symlink()]
            if existing:
                if any(x.is_symlink() or not x.is_file() or x.read_bytes() != raw
                       for x in existing):
                    raise ValueError("destination already contains different bytes")
                counts["identical_existing"] += 1
                target = existing[0]
            else:
                counts["new"] += 1
                if a.apply or a.move:
                    save_exact(target, raw)
                    counts["copied"] += 1
            if a.move:
                if target.read_bytes() != raw or path.read_bytes() != raw:
                    raise ValueError("source or destination changed; source retained")
                path.unlink()
                counts["removed_source"] += 1
        except (OSError, ValueError) as exc:
            counts["conflicts_or_errors"] += 1
            if len(samples) < 20:
                samples.append({"path": str(path), "error": str(exc)})
        if counts["examined"] % 10000 == 0:
            print("Examined", counts["examined"], flush=True)
    print(json.dumps({"source": str(source), "mode": "move" if a.move else
                      "copy" if a.apply else "dry-run",
                      "destinations": {y: str(r) for y, r in targets.items()},
                      "years": dict(sorted(years.items())),
                      "counts": dict(counts), "samples": samples}, indent=2))
    return 1 if counts["conflicts_or_errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
