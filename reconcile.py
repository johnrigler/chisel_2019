#!/usr/bin/env python3
"""Reconcile the full 2019 archive with relocated raw files and metadata.

Dry run by default. No raw transaction, staging file or SQLite database is changed.
"""
import argparse
import datetime as dt
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
TXROOT = DATA / "transactions"
STAGING = ROOT / "chisel_data"
INDEX = DATA / "index/portal.index.json"
MANIFEST = DATA / "manifest.json"
SEED = ROOT / "index/bsv.json"
LOW = int(dt.datetime(2019, 1, 1, tzinfo=dt.timezone.utc).timestamp())
HIGH = int(dt.datetime(2020, 1, 1, tzinfo=dt.timezone.utc).timestamp())
TXID = re.compile(r"[0-9a-f]{64}")
ALIASES = {"btc": "bitcoin", "doge": "dogecoin", "dgb": "digibyte",
           "ltc": "litecoin", "rvn": "ravencoin", "polygon": "evm"}
FIELDS = ("title", "blockHeight", "transactionIndex", "transactionBytes",
          "dataBytes", "dataComplete", "dataOutputs", "selectionReasons",
          "opReturnText", "primaryUrl", "files", "coinbase", "explorerUrl",
          "protocol", "mime", "contractName", "contractAddress")
GENERIC = {"", "BSV transaction", "BSV data output", "BSV large transaction"}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def rows(value):
    if isinstance(value, list):
        yield from (item for item in value if isinstance(item, dict))
    elif isinstance(value, dict):
        for field in ("transactions", "records", "rows", "entries", "files"):
            if isinstance(value.get(field), (list, dict)):
                yield from rows(value[field])
                return
        if value.get("txid") or value.get("hash"):
            yield value
        else:
            for k, item in value.items():
                if isinstance(item, dict) and TXID.fullmatch(str(k).lower()):
                    yield {"txid": k, **item}
                elif k in ("bsv", "bitcoin", "dogecoin", "digibyte", "litecoin", "ravencoin", "evm"):
                    for row in rows(item):
                        yield {"coin": k, **row}


def identity(row, fallback=""):
    summary = row.get("summary") or {}
    coin = str(row.get("coin") or row.get("chain") or summary.get("coin") or fallback).lower()
    coin = ALIASES.get(coin, coin)
    txid = str(row.get("txid") or row.get("hash") or summary.get("txid") or "").lower().removeprefix("0x")
    return (coin, txid) if coin and TXID.fullmatch(txid) else None


def timestamp(value):
    for key in ("blocktime", "blockTime", "block_time", "time"):
        t = value.get(key)
        if isinstance(t, (int, float)) and not isinstance(t, bool):
            if t > 1_000_000_000_000:
                t /= 1000
            if LOW <= t < HIGH:
                return int(t)
            if t > 0:
                return None
    return None


def metadata(row):
    summary = row.get("summary") or {}
    result = {}
    for key in FIELDS:
        val = summary.get(key, row.get(key))
        if val is None or val == "":
            continue
        # Keep the browser index compact; never copy raw payloads or raw paths.
        if isinstance(val, str):
            val = val[:2000]
        if key == "files" and isinstance(val, list):
            val = [{k: v for k, v in f.items()
                    if k in ("protocol", "output", "part", "mime", "mimeSource",
                             "bytes", "availableBytes", "complete", "encoding", "name")
                    and isinstance(v, (str, int, float, bool))}
                   for f in val[:32] if isinstance(f, dict)]
        if len(json.dumps(val)) <= 12000:
            result[key] = val
    return result


def merge(target, incoming, prefer=False):
    for key, value in incoming.items():
        if key == "title":
            old = target.get(key, "")
            if not old or old in GENERIC or old.lower().startswith("transaction "):
                if value not in GENERIC or not old:
                    target[key] = value
            elif prefer and value not in GENERIC and not value.lower().startswith("transaction "):
                target[key] = value
        elif prefer or key not in target or target[key] is None or target[key] == "":
            target[key] = value


def locate(coin, txid):
    direct = TXROOT / coin / (txid + ".json")
    shard = TXROOT / coin / txid[:2] / direct.name
    for path in (direct, shard):
        if path.is_file() and not path.is_symlink():
            return path
    return None


def base_record(coin, txid, path):
    tx = load(path)
    if not isinstance(tx, dict):
        raise ValueError("raw JSON is not an object")
    raw = tx.get("tx") if isinstance(tx.get("tx"), dict) else tx
    actual = identity(raw, coin)
    if actual != (coin, txid):
        raise ValueError("raw transaction identity mismatch")
    t = timestamp(raw)
    if raw is not tx and not any(raw.get(k) for k in ("blocktime", "blockTime", "block_time", "time")):
        t = timestamp(tx)
    if t is None:
        raise ValueError("unknown or out-of-year timestamp")
    ticker = {"bsv": "BSV", "dogecoin": "DOGE", "digibyte": "DGB",
              "litecoin": "LTC", "bitcoin": "BTC", "ravencoin": "RVN"}.get(coin, coin.upper())
    scripts = [str((v.get("scriptPubKey") or {}).get("hex", "")).lower()
               for v in raw.get("vout", []) if isinstance(v, dict)]
    outputs = sum(s.startswith(("6a", "006a")) for s in scripts)
    summary = {"txid": txid, "coin": coin, "ticker": ticker,
               "blockTime": t, "blockHeight": raw.get("blockheight") or raw.get("blockHeight"),
               "transactionBytes": raw.get("size"), "dataOutputs": outputs,
               "title": ticker + (" data output" if outputs else " transaction")}
    if coin == "bsv":
        summary["explorerUrl"] = "https://whatsonchain.com/tx/" + txid
    return {"txid": txid, "coin": coin, "ticker": ticker, "sourceId": coin,
            "rawPath": path.relative_to(DATA).as_posix(), "summary": summary,
            "streamLabel": ticker + " curated history", "discoverySource": "curated"}


def archive_order(row):
    summary = row.get("summary") or {}
    return (int(summary.get("blockHeight") or 0),
            int(summary["transactionIndex"]) if summary.get("transactionIndex") is not None else -1,
            int(summary.get("blockTime") or row.get("blockTime") or 0),
            str(row.get("txid") or ""))

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--apply", action="store_true", help="write generated JSON catalog and manifest")
    args = p.parse_args()
    if not TXROOT.is_dir() or not SEED.is_file():
        p.error("expected data/transactions and original index/bsv.json")
    selected = {}
    errors = []
    counts = Counter()
    candidates = sorted((f for f in (TXROOT / "bsv").rglob("*.json")
                         if f.is_file() and not f.is_symlink() and TXID.fullmatch(f.stem)),
                        key=lambda f: (len(f.relative_to(TXROOT).parts), f.as_posix()))
    def add(key, path):
        try:
            selected[key] = base_record(*key, path)
            return True
        except (ValueError, OSError, TypeError) as exc:
            errors.append({"path": str(path.relative_to(ROOT)), "error": str(exc)})
            return False

    for path in candidates:
        key = ("bsv", path.stem)
        if key in selected:
            counts["duplicates"] += 1
            continue
        if add(key, path):
            counts["rawIndexed"] += 1
    seed = list(rows(load(SEED)))
    for row in seed:
        key = identity(row, "bsv")
        if not key:
            continue
        if key not in selected:
            path = locate(*key)
            if not path or not add(key, path):
                errors.append({"txid": key[1], "error": "original record unavailable or invalid"})
                counts["missingOriginal"] += 1
                continue
            counts["originalAdded"] += 1

    # Scan old portable indexes and BSV snapshots one at a time. Do not
    # publish the copied cross-year SQLite databases or their raw paths.
    sources = [STAGING / "index/portal.index.json",
               STAGING / "index/transactions.index.json"]
    sources += sorted((STAGING / "bsv/index").glob("*.json"))
    matched = set()
    for source in sources:
        if not source.is_file():
            continue
        counts["metadataFiles"] += 1
        try:
            content = source.read_text(encoding="utf-8")
            for row in rows(json.loads(content)):
                key = identity(row, "bsv" if source.parent.parent.name == "bsv" else "")
                if key in selected:
                    merge(selected[key]["summary"], metadata(row))
                    matched.add(key)
        except (ValueError, OSError, TypeError) as exc:
            errors.append({"path": str(source.relative_to(ROOT)), "error": str(exc)})
    counts["matchedHistoricalMetadata"] = len(matched)

    # Preserve curated annotations from the original and previous local index.
    # Original explicit titles have highest precedence; raw identity/time/path
    # are always determined from the relocated transaction itself.
    for source in (INDEX, SEED):
        if source.is_file():
            for row in rows(load(source)):
                key = identity(row, "bsv")
                if key in selected:
                    merge(selected[key]["summary"], metadata(row), prefer=True)

    # SQLite extraction supplies authoritative block ordering and payload summaries.
    for source in sorted((DATA / "metadata/bsv/sqlite").glob("*/*.json")):
        counts["sqliteMetadataFiles"] += 1
        try:
            row = load(source)
            key = identity(row, "bsv")
            if key not in selected:
                counts["sqliteWithoutIndexedRaw"] += 1
                continue
            summary = selected[key]["summary"]
            merge(summary, metadata(row), prefer=True)
            for src, dst in (("height", "blockHeight"), ("tx_index", "transactionIndex"), ("time", "blockTime")):
                if row.get(src) is not None:
                    summary[dst] = row[src]
            counts["matchedSqliteMetadata"] += 1
        except (ValueError, OSError, TypeError) as exc:
            errors.append({"path": str(source.relative_to(ROOT)), "error": str(exc)})
    for row in selected.values():
        row["streamLabel"] = "BSV historical archive"
        row["discoverySource"] = "archive"

    catalog = {"version": 1, "year": 2019,
               "transactions": sorted(selected.values(), key=archive_order, reverse=True)}
    counts["catalogRecords"] = len(selected)
    report = {"counts": dict(counts), "errors": errors}
    print(json.dumps(report, indent=2))
    if counts["missingOriginal"] or len(selected) < 100:
        p.error("refusing to replace catalog with incomplete curated collection")
    if args.apply:
        manifest = load(MANIFEST)
        manifest.update({"records": len(selected), "year": 2019,
                         "defaultIndex": "index/portal.index.json",
                         "remoteBaseUrls": []})
        manifest.pop("hashes", None)
        for path, value in ((INDEX, catalog), (MANIFEST, manifest)):
            temp = path.with_suffix(".json.tmp")
            temp.write_text(json.dumps(value, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
            temp.replace(path)
        print("Updated data/index/portal.index.json and data/manifest.json")
    else:
        print("Dry run. Add --apply to write the two generated files.")


if __name__ == "__main__":
    main()
