#!/usr/bin/env python3
"""Recover annual BSV metadata and artifacts from the scanner SQLite database."""
import argparse
import datetime as dt
import hashlib
import json
import re
import sqlite3
from pathlib import Path

EXT = {"text/html":"html","text/plain":"txt","text/markdown":"md","image/jpeg":"jpg","image/jpg":"jpg","image/png":"png","image/gif":"gif","image/webp":"webp","image/svg+xml":"svg","audio/mp3":"mp3","audio/mpeg":"mp3","audio/wav":"wav","audio/ogg":"ogg","audio/midi":"mid","audio/x-m4a":"m4a","audio/x-wav":"wav","video/webm":"webm","video/ogg":"ogv","video/mpeg":"mpeg","video/mp4":"mp4","application/pdf":"pdf","application/json":"json","text/javascript":"js","application/javascript":"js","application/x-javascript":"js","text/css":"css","text/x-python":"py","application/x-shellscript":"sh","application/x-nes-rom":"nes","application/x-gzip":"gz","application/vnd.openxmlformats-officedocument.wordprocessingml.document":"docx","application/vnd.openxmlformats-officedocument.spreadsheetml.sheet":"xlsx"}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("database", type=Path)
    p.add_argument("--repo", type=Path, default=Path.cwd())
    p.add_argument("--year", type=int)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--limit", type=int)
    a = p.parse_args()
    root = a.repo.resolve()
    m = re.fullmatch(r"chisel_(\d{4})", root.name, re.I)
    year = a.year or (int(m.group(1)) if m else None)
    if not year or not root.is_dir() or not (root / ".git").exists():
        p.error("Use --repo pointing to a local Chisel git checkout and specify --year if needed")
    if m and year != int(m.group(1)):
        p.error("Year does not match destination repository")
    if a.limit is not None and a.limit < 1:
        p.error("--limit must be positive")
    bounds = [int(dt.datetime(y,1,1,tzinfo=dt.timezone.utc).timestamp()) for y in (year,year+1)]
    db = sqlite3.connect(a.database.resolve().as_uri()+"?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    counts = dict(records=0, artifacts=0, unresolved=0, written=0, existing=0, conflicts=0)
    def save(path, data):
        if not path.resolve().is_relative_to(root):
            raise ValueError("Destination escapes repository")
        if path.exists():
            if path.read_bytes() == data:
                counts["existing"] += 1
            else:
                counts["conflicts"] += 1
                print("CONFLICT", path)
            return
        if a.apply:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as out:
                out.write(data)
            counts["written"] += 1
    def jsonbytes(obj):
        return (json.dumps(obj, ensure_ascii=False, indent=2)+"\n").encode()
    query = """SELECT t.*, b.time, b.hash AS block_hash FROM transactions t
        JOIN blocks b ON b.height=t.height WHERE b.time>=? AND b.time<?
        AND t.selected=1 ORDER BY t.height DESC,t.tx_index DESC"""
    if a.limit:
        query += " LIMIT ?"
        bounds.append(a.limit)
    for r in db.execute(query,bounds):
        txid = r["txid"].lower()
        if not re.fullmatch(r"[0-9a-f]{64}",txid):
            raise ValueError("Invalid TXID")
        counts["records"] += 1
        summary = json.loads(r["summary"]) if r["summary"] else {}
        raw = json.loads(r["raw"]) if r["raw"] else {}
        meta = dict(txid=txid,height=r["height"],tx_index=r["tx_index"],time=r["time"],block_hash=r["block_hash"],summary=summary,artifacts=[])
        for f in summary.get("files",[]):
            entry = dict(f)
            meta["artifacts"].append(entry)
            try:
                if f["protocol"] != "B" or not f["complete"]:
                    raise ValueError("Unsupported protocol or incomplete payload")
                vout = next(v for v in raw["vout"] if v["n"] == f["output"])
                tokens = vout["scriptPubKey"]["asm"].split()
                if tokens[:2] == ["OP_FALSE","OP_RETURN"]:
                    tokens = tokens[2:]
                elif tokens[:1] == ["OP_RETURN"]:
                    tokens = tokens[1:]
                else:
                    raise ValueError("Unsupported script prefix")
                if bytes.fromhex(tokens[0]) != b"19HxigV4QyBv3tHpQVcUEQyq1pzZVdoAut":
                    raise ValueError("Unrecognized B prefix")
                payload = bytes.fromhex(tokens[f["part"]])
                if len(payload) != f["bytes"] or len(payload) != f["availableBytes"]:
                    raise ValueError("Payload length mismatch")
                # Store active content as inert binary, not executable web pages.
                mime = f["mime"].lower().split(";")[0].strip()
                ext = EXT.get(mime,"bin")
                path = root / "data/artifacts/bsv" / txid[:2] / (f'{txid}-{f["output"]}-{f["part"]}.{ext}.bin')
                save(path,payload)
                entry.update(path=str(path.relative_to(root)),sha256=hashlib.sha256(payload).hexdigest())
                counts["artifacts"] += 1
            except (KeyError, IndexError, StopIteration, TypeError, ValueError) as e:
                entry["recovery_error"] = str(e)
                counts["unresolved"] += 1
        save(root / "data/metadata/bsv/sqlite" / txid[:2] / (txid+".json"),jsonbytes(meta))
        if raw:
            base = root / "data/transactions/bsv"
            target = base / txid[:2] / (txid+".json")
            if (base / (txid+".json")).exists() or target.exists():
                counts["existing"] += 1
            else:
                save(target,jsonbytes(raw))
    db.close()
    print(json.dumps(dict(year=year,apply=a.apply,**counts),indent=2))

if __name__ == "__main__":
    main()
