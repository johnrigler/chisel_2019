#!/usr/bin/env python3
"""Assemble a static archive from a pinned Chisel checkout (build time only)."""
import datetime as dt
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
cfg = json.loads((ROOT / "archive.json").read_text())
core = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2]).resolve()
name = sys.argv[3] if len(sys.argv) > 3 else ROOT.name
if out.exists():
    raise SystemExit("Output must be a new directory.")
actual = subprocess.check_output(["git", "-C", str(core), "rev-parse", "HEAD"], text=True).strip()
if actual != cfg["core"]["ref"]:
    raise SystemExit("Core checkout does not match archive.json.")
UTC = dt.timezone.utc
def stamp(year):
    return dt.datetime(year, 1, 1, tzinfo=UTC).timestamp()
m = re.fullmatch(r"chisel_(\d{4})", name, re.I)
if m:
    year = int(m[1])
    low, high = stamp(year), stamp(year+1)
elif name.lower() == "chisel_legacy":
    low, high = 0, stamp(2019)
else:
    low, high = 0, 0  # Unassigned template can only publish an empty index.
manifest = json.loads((ROOT / "data/manifest.json").read_text())
paths = {manifest["defaultIndex"]} | {p["path"] for p in manifest.get("pages", [])}
if manifest.get("remoteBaseUrls") or manifest.get("baseUrl") not in (None, "./", ""):
    raise SystemExit("Archive manifests must resolve locally.")
for relative in paths:
    path = (ROOT / "data" / relative).resolve()
    if not path.is_relative_to(ROOT / "data"):
        raise SystemExit("Index path escapes local data.")
    index = json.loads(path.read_text())
    rows = index if isinstance(index, list) else index["transactions"]
    for row in rows:
        summary = row.get("summary") or {}
        t = summary.get("blockTime") or row.get("blockTime")
        if not isinstance(t, (int, float)) or isinstance(t, bool) or not (t > 0 and low <= t < high):
            raise SystemExit("Missing or out-of-scope UTC blockTime: " + str(row.get("txid")))
out.mkdir()
# Copy the browser application, not upstream transaction collections or server tools.
for item in core.iterdir():
    if item.is_file() and (item.suffix in {".html", ".js", ".css", ".svg", ".webmanifest"} or item.name in {".nojekyll", "b57.json"}):
        shutil.copy2(item, out / item.name)
for directory in ("vendor", "fixtures/etch", "THIRD_PARTY_LICENSES"):
    src = core / directory
    if src.exists():
        shutil.copytree(src, out / directory)
shutil.copytree(ROOT / "data", out / "data")
for file in ("archive.json", "chisel.portal.config.json"):
    shutil.copy2(ROOT / file, out / file)
# Remove the upstream inline global-feed preview, including its origin-wide cache read.
page = out / "index.html"
html = page.read_text()
html, count = re.subn(r"<script>\s*\(function\(\)\{\s*if\(document\.body\.dataset\.mode!==\"portal\"\)return;\s*const list=document\.getElementById\(\"portalTransactionList\"\);.*?</script>", "", html, flags=re.S)
if count != 1:
    raise SystemExit("Upstream boot preview changed; review archive build.")
page.write_text(html)
# Namespace the recent-feed cache so archive previews do not inherit the main feed.
store = out / "chisel.portal.store.js"
s = store.read_text()
key = '"chisel.portal.recentDisplay.v1"'
if s.count(key) != 1:
    raise SystemExit("Upstream cache key changed; review archive build.")
store.write_text(s.replace(key, json.dumps("chisel.archive." + name + ".recentDisplay.v1")))
# Service Worker cache names must not collide with other Pages project sites.
worker = out / "service-worker.js"
worker.write_text(worker.read_text().replace("chisel-shell-", "chisel-archive-" + name + "-shell-"))
# The upstream boot code requests this script unconditionally.
(out / "data-bundled").mkdir()
(out / "data-bundled/portal-first-page.js").write_text("window.CHISEL_PORTAL_FIRST_PAGE = {transactions: []};\n")
print("Static archive assembled:", out)
