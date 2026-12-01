#!/usr/bin/env python3
"""Promote readable BSV content in this archive. Dry run unless --apply."""
import argparse
import json
import re
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
ROOT = DATA / "transactions/bsv"
INDEX = DATA / "index/portal.index.json"
PROMOTED = DATA / "index/promoted.bsv.json"
MANIFEST = DATA / "manifest.json"
TXID = re.compile(r"[0-9a-f]{64}")
WORDS = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?", re.UNICODE)

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def write(path, value):
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(value, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)

def classify(summary, args):
    for file in summary.get("files") or []:
        mime = str(file.get("mime", "")).lower().split(";")[0]
        if file.get("complete") and (mime.startswith(("image/", "audio/", "video/", "text/")) or mime in ("application/pdf", "application/json") or mime.startswith("application/vnd.openxmlformats-")):
            return "recognized-file"
    text = str(summary.get("opReturnText") or "").strip()
    # Ignore URLs, hex strings and long opaque tokens when scoring prose.
    text = re.sub(r"https?://\S+|\b[0-9a-fA-F]{16,}\b|\S{40,}", " ", text)
    words = [w for w in WORDS.findall(text) if 2 <= len(w) <= 24]
    letters = sum(c.isalpha() for c in text)
    visible = sum(not c.isspace() for c in text)
    if (len(text.strip()) >= args.min_chars and len(words) >= args.min_words
            and len(set(w.casefold() for w in words)) >= args.min_words
            and visible and letters / visible >= 0.65
            and sum(c.isspace() for c in text) >= args.min_words - 1
            and all(c.isprintable() or c.isspace() for c in text)):
        return "readable-text"
    return ""

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--min-chars", type=int, default=40)
    p.add_argument("--min-words", type=int, default=6)
    p.add_argument("--sample", type=int, default=12)
    args = p.parse_args()
    if args.min_chars < 1 or args.min_words < 1 or args.sample < 0:
        p.error("invalid thresholds")
    catalog = read(INDEX)
    manifest = read(MANIFEST)
    promoted = []
    counts = Counter()
    examples = Counter()
    seen = set()
    for row in catalog["transactions"]:
        txid = str(row.get("txid", ""))
        if row.get("coin") != "bsv" or not TXID.fullmatch(txid) or txid in seen:
            continue
        seen.add(txid)
        direct = ROOT / (txid + ".json")
        shard = ROOT / txid[:2] / direct.name
        summary = row.get("summary") or {}
        if direct.is_file() and not direct.is_symlink():
            reason = "already-promoted"
        elif shard.is_file() and not shard.is_symlink():
            reason = classify(summary, args)
        else:
            counts["missing-raw"] += 1
            continue
        if not reason:
            counts["uncurated"] += 1
            continue
        counts[reason] += 1
        if examples[reason] < args.sample and reason != "already-promoted":
            print(reason, txid, repr(str(summary.get("opReturnText") or "")[:160]))
            examples[reason] += 1
        if args.apply and reason != "already-promoted":
            if direct.exists() or direct.is_symlink():
                raise RuntimeError("destination exists: " + str(direct))
            shard.rename(direct)
        row["rawPath"] = direct.relative_to(DATA).as_posix()
        promoted.append(row)
    print(json.dumps({"apply": args.apply, "scanned": len(seen), "promoted": len(promoted), "counts": dict(counts)}, indent=2))
    if args.apply:
        # Keep full index usable after moves, and publish a separate curated index.
        write(INDEX, catalog)
        write(PROMOTED, {**catalog, "transactions": promoted})
        manifest["promotedIndex"] = "index/promoted.bsv.json"
        manifest["promotedRecords"] = len(promoted)
        write(MANIFEST, manifest)
    else:
        print("Dry run. Add --apply to move files and write catalogs.")

if __name__ == "__main__":
    main()
