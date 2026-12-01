#!/usr/bin/env python3
"""Recover media from the reconciled 2019 catalog, without editing raw transactions.

Default: dry run. --apply publishes recovered files under data/assets/bsv/
and updates the portal catalog. Uses only Python's standard library.
"""
import argparse
import binascii
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from extract import pushes, media, sniff, MEDIA

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
INDEX = DATA / "index/portal.index.json"
P2PKH = re.compile(r"76a914([0-9a-f]{40})88ac")
GENERIC = {"BSV transaction", "BSV data output", "BSV large transaction"}
LIMIT = 20_000_000


def address_images(outputs):
    # Search contiguous P2PKH hash streams. No claim that these are spendable
    # addresses or that all output hashes represent data.
    run = []
    def scan(parts):
        if not parts or len(parts) * 20 > LIMIT:
            return
        data = b"".join(p[1] for p in parts)
        for signature, end in ((b"\xff\xd8\xff", b"\xff\xd9"),
                               (b"\x89PNG\r\n\x1a\n", b"IEND\xaeB\x60\x82")):
            start = data.find(signature)
            while start >= 0:
                stop = data.find(end, start + len(signature))
                if stop < 0:
                    break
                stop += len(end)
                candidate = data[start:stop]
                mime = sniff(candidate)
                if mime and len(candidate) >= 32:
                    yield mime, candidate, "p2pkh-hash-stream", parts[start // 20][0], None
                start = data.find(signature, stop)
    for i, output in enumerate(outputs):
        script = str((output.get("scriptPubKey") or {}).get("hex", "")).lower()
        m = P2PKH.fullmatch(script)
        if m:
            run.append((i, bytes.fromhex(m[1])))
        else:
            yield from scan(run)
            run = []
    yield from scan(run)


def recover(raw, counts):
    outputs = raw.get("vout") or []
    for i, output in enumerate(outputs):
        try:
            script = bytes.fromhex((output.get("scriptPubKey") or {}).get("hex", ""))
            parts = pushes(script)
        except (ValueError, TypeError) as exc:
            counts["invalidOrTruncatedScripts"] += 1
            continue
        if parts is None:
            continue
        for j, part in enumerate(parts):
            try:
                found = media(part)
            except (ValueError, binascii.Error):
                counts["invalidOrTruncatedMedia"] += 1
                continue
            if found:
                yield (*found, i, j)
    yield from address_images(outputs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    catalog = json.loads(INDEX.read_text())
    if catalog.get("year") != 2019:
        parser.error("expected reconciled 2019 catalog; run reconcile.py first")
    counts = Counter()
    errors = []
    for row in catalog["transactions"]:
        if row.get("coin") != "bsv":
            continue
        txid = row["txid"]
        try:
            path = (DATA / row["rawPath"]).resolve()
            if not path.is_relative_to(DATA / "transactions") or path.stem != txid:
                raise ValueError("invalid raw path")
            raw = json.loads(path.read_text())
            raw = raw.get("tx", raw)
            if raw.get("txid") != txid:
                raise ValueError("TXID mismatch")
            counts["scanned"] += 1
            seen = set()
            recovered = []
            for mime, payload, encoding, output, part in recover(raw, counts):
                if len(payload) > LIMIT:
                    counts["oversize"] += 1
                    continue
                digest = hashlib.sha256(payload).hexdigest()
                if digest in seen:
                    continue
                seen.add(digest)
                filename = digest + "." + MEDIA[mime]
                relative = Path("assets") / "bsv" / txid / filename
                target = DATA / relative
                entry = {"mime": mime, "bytes": len(payload), "sha256": digest,
                         "output": output, "part": part, "encoding": encoding,
                         "assetPath": relative.as_posix(),
                         "validation": "file-markers" if mime.startswith("image/") else "container-header"}
                recovered.append(entry)
                counts["recoveredFiles"] += 1
                counts[mime] += 1
                if args.apply:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if not target.exists() or hashlib.sha256(target.read_bytes()).hexdigest() != digest:
                        target.write_bytes(payload)
                    sidecar = target.with_suffix(".json")
                    sidecar.write_text(json.dumps({"txid": txid, "rawPath": row["rawPath"], **entry}, indent=2) + "\n")
            if recovered:
                counts["enrichedTransactions"] += 1
                summary = row.setdefault("summary", {})
                summary["recoveredMedia"] = recovered
                if summary.get("title") in GENERIC:
                    kinds = sorted({f["mime"] for f in recovered})
                    summary["title"] = "BSV " + ", ".join(kinds)
                print(txid, ", ".join(f["mime"] + " " + str(f["bytes"]) + " bytes" for f in recovered))
            elif any(f.get("complete") is False for f in row.get("summary", {}).get("files", [])):
                counts["knownIncomplete"] += 1
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            errors.append({"txid": txid, "error": str(exc)})
    print(json.dumps({"counts": dict(counts), "errors": errors}, indent=2))
    if errors:
        raise SystemExit("Record errors: catalog not replaced; inspect report.")
    if args.apply:
        temp = INDEX.with_suffix(".json.tmp")
        temp.write_text(json.dumps(catalog, indent=2, ensure_ascii=True) + "\n")
        temp.replace(INDEX)
        print("Updated", INDEX.relative_to(ROOT))
    else:
        print("Dry run. Use --apply to publish assets and enrich the catalog.")


if __name__ == "__main__":
    main()
