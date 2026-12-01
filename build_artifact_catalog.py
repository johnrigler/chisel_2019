#!/usr/bin/env python3
"""Build a static catalog from extracted BSV metadata; never execute artifacts."""
import argparse
import hashlib
import json
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

class Title(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inside = False
        self.parts = []
    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.inside = True
    def handle_endtag(self, tag):
        if tag == "title":
            self.inside = False
    def handle_data(self, data):
        if self.inside:
            self.parts.append(data)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", type=Path, default=Path(__file__).resolve().parent)
    p.add_argument("--apply", action="store_true")
    a = p.parse_args()
    root = a.repo.resolve()
    source = root / "data/metadata/bsv/sqlite"
    if not source.is_dir():
        p.error("Missing extracted SQLite metadata directory")
    rows = []
    statuses = Counter()
    mimes = Counter()
    records = 0
    for path in sorted(source.glob("*/*.json")):
        meta = json.loads(path.read_text(encoding="utf-8"))
        records += 1
        for artifact in meta.get("artifacts", []):
            row = {k: meta.get(k) for k in ("txid","height","tx_index","time","block_hash")}
            row.update(artifact)
            status = "unresolved"
            if artifact.get("path"):
                target = (root / artifact["path"]).resolve()
                if not target.is_relative_to(root / "data/artifacts/bsv"):
                    status = "invalid_path"
                elif not target.is_file():
                    status = "missing"
                else:
                    payload = target.read_bytes()
                    if len(payload) != artifact.get("bytes") or hashlib.sha256(payload).hexdigest() != artifact.get("sha256"):
                        status = "checksum_or_size_mismatch"
                    else:
                        status = "verified"
                        if artifact.get("mime","").split(";")[0].lower() == "text/html":
                            parser = Title()
                            try:
                                parser.feed(payload.decode("utf-8", errors="replace"))
                                row["title"] = " ".join("".join(parser.parts).split())[:300]
                            except (ValueError, AssertionError):
                                row["title"] = ""
            row["status"] = status
            statuses[status] += 1
            mimes[row.get("mime") or "unknown"] += 1
            rows.append(row)
    rows.sort(key=lambda r: (-r["height"], -r["tx_index"], r.get("output",0), r.get("part",0)))
    summary = {"records_scanned":records,"artifact_count":len(rows),"status_counts":dict(statuses),"mime_counts":dict(sorted(mimes.items()))}
    print(json.dumps(summary,indent=2))
    if a.apply:
        dest = root / "data/index/artifacts.bsv.json"
        dest.parent.mkdir(parents=True,exist_ok=True)
        tmp = dest.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({"schema_version":1,**summary,"artifacts":rows},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        tmp.replace(dest)
        print(dest)
    if any(statuses[k] for k in ("invalid_path","missing","checksum_or_size_mismatch")):
        raise SystemExit(1)

if __name__ == "__main__":
    main()
