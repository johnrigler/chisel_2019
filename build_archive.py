#!/usr/bin/env python3
"""Assemble a static archive from a pinned Chisel checkout (build time only)."""
import datetime as dt
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if (ROOT / "archive-layout.json").exists() or (ROOT / "archive-layout.json").is_symlink():
    from archive_core import verify
    cfg = json.loads((ROOT / "archive.json").read_text())
    core = Path(sys.argv[1]).resolve()
    if core != (ROOT / "core").resolve():
        raise SystemExit("Use the archive's committed core directory.")
    verify(core, cfg["core"])
    env = dict(__import__("os").environ, PYTHONDONTWRITEBYTECODE="1")
    raise SystemExit(subprocess.call([sys.executable, str(core / "tools/archive_browse.py"), str(ROOT),
        sys.argv[2], "johnrigler/chisel_2019", "--portable"], env=env))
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
# The promoted BSV files are the curated front page, not the full shard tree.
# Preserve the hand-selected historical records and their richer metadata.
def curated_index(index):
    if not m or year != 2019:
        return index
    # A locally reconciled catalog is authoritative; do not regenerate it at deploy time.
    if isinstance(index, dict) and index.get("year") == 2019:
        return index
    root = ROOT / "data/transactions/bsv"
    original = {row["txid"]: row for row in index["transactions"]}
    def locate(txid):
        direct = root / (txid + ".json")
        shard = root / txid[:2] / direct.name
        return direct if direct.is_file() else shard
    candidates = sorted(
        (p for p in root.glob("*.json")
         if p.is_file() and re.fullmatch(r"[0-9a-f]{64}", p.stem)),
        key=lambda p: (-p.stat().st_size, p.name))
    selected = {}
    for path in candidates:
        if len(selected) == 100:
            break
        tx = json.loads(path.read_text(encoding="utf-8"))
        txid = path.stem
        if tx.get("txid") != txid:
            raise SystemExit("Promoted TXID mismatch: " + txid)
        t = tx.get("blocktime") or tx.get("blockTime") or tx.get("time")
        if not isinstance(t, (int, float)) or isinstance(t, bool) or not low <= t < high:
            print("Skipping out-of-year or undated promoted record:", txid)
            continue
        if txid in original:
            row = dict(original[txid])
        else:
            outputs = tx.get("vout") or []
            data_outputs = sum(
                1 for v in outputs
                if (v.get("scriptPubKey") or {}).get("hex", "").lower().startswith(("6a", "006a")))
            summary = {
                "txid": txid, "coin": "bsv", "ticker": "BSV",
                "title": "BSV data output" if data_outputs else "BSV transaction",
                "blockTime": t, "blockHeight": tx.get("blockheight") or tx.get("blockHeight"),
                "transactionBytes": tx.get("size"), "dataOutputs": data_outputs,
                "explorerUrl": "https://whatsonchain.com/tx/" + txid,
            }
            row = {"txid": txid, "coin": "bsv", "ticker": "BSV", "sourceId": "bsv",
                   "summary": summary, "streamLabel": "BSV curated history",
                   "discoverySource": "curated"}
        row["rawPath"] = path.relative_to(ROOT / "data").as_posix()
        selected[txid] = row
    promoted_count = len(selected)
    for txid, old in original.items():
        if txid in selected:
            continue
        row = dict(old)
        path = locate(txid)
        if path.is_file():
            row["rawPath"] = path.relative_to(ROOT / "data").as_posix()
        else:
            print("Historical raw transaction missing:", txid)
        selected[txid] = row
    print(f"Archive index: {promoted_count} promoted + {len(selected)-promoted_count} original = {len(selected)} unique records")
    return {"version": index.get("version", 1), "transactions": list(selected.values())}

def archive_order(row):
    summary = row.get("summary") or {}
    return (int(summary.get("blockHeight") or 0),
            int(summary["transactionIndex"]) if summary.get("transactionIndex") is not None else -1,
            int(summary.get("blockTime") or row.get("blockTime") or 0),
            str(row.get("txid") or ""))

paths = {manifest["defaultIndex"]} | {p["path"] for p in manifest.get("pages", [])}
archive_indexes = {}
if manifest.get("remoteBaseUrls") or manifest.get("baseUrl") not in (None, "./", ""):
    raise SystemExit("Archive manifests must resolve locally.")
for relative in paths:
    path = (ROOT / "data" / relative).resolve()
    if not path.is_relative_to(ROOT / "data"):
        raise SystemExit("Index path escapes local data.")
    index = json.loads(path.read_text())
    if relative == manifest["defaultIndex"]:
        index = curated_index(index)
    if m and year == 2019:
        records = index if isinstance(index, list) else index["transactions"]
        records.sort(key=archive_order, reverse=True)
    archive_indexes[relative] = index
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
for relative, index in archive_indexes.items():
    (out / "data" / relative).write_text(json.dumps(index, separators=(",", ":")) + "\n")
default_index = archive_indexes[manifest["defaultIndex"]]
manifest["records"] = len(default_index if isinstance(default_index, list) else default_index["transactions"])
(out / "data/manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
for file in ("archive.json", "chisel.portal.config.json"):
    shutil.copy2(ROOT / file, out / file)
if m and year == 2019:
    config_path = out / "chisel.portal.config.json"
    config = json.loads(config_path.read_text())
    config["portalPageSize"] = 100
    config["backgroundHydrateTransactions"] = False
    config_path.write_text(json.dumps(config, indent=2) + "\n")
# Remove the upstream inline global-feed preview, including its origin-wide cache read.
page = out / "index.html"
html = page.read_text()
html, count = re.subn(r"<script>\s*\(function\(\)\{\s*if\(document\.body\.dataset\.mode!==\"portal\"\)return;\s*const list=document\.getElementById\(\"portalTransactionList\"\);.*?</script>", "", html, flags=re.S)
if count == 0:
    bundle = out / "chisel.bundle.js"
    b = bundle.read_text()
    needle = 'if(document.body.dataset.mode!=="portal")return;'
    if b.count(needle) != 1:
        raise SystemExit("Upstream bundle boot preview changed.")
    bundle.write_text(b.replace(needle, "return; // Archive disables global boot preview.", 1))
elif count != 1:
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
catalog_json = json.dumps(default_index, separators=(",", ":"), ensure_ascii=True)
catalog_rev = hashlib.sha256(catalog_json.encode()).hexdigest()[:16]
(out / "data-bundled/portal-first-page.js").write_text(
    "window.CHISEL_PORTAL_FIRST_PAGE = " + catalog_json + ";\n")
# Export a content-addressed copy for other Chisel instances and fresh HTTP loads.
catalog_path = "index/portal." + catalog_rev + ".json"
(out / "data" / catalog_path).write_text(catalog_json + "\n")
manifest["defaultIndex"] = catalog_path
(out / "data/manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
print("Published catalog:", catalog_path, manifest["records"], "records")
print("Static archive assembled:", out)


# Archive-only browser isolation. Preserve core signing/identity storage,
# but prevent a remembered live account feed from taking over this archive.
portal = out / "chisel.portal.js"
s = portal.read_text()
prefix = "const ARCHIVE_LOW = " + str(int(low)) + "; const ARCHIVE_HIGH = " + str(int(high)) + "; const ARCHIVE_NAMESPACE = " + json.dumps("chisel.archive." + name) + ";\n"
needle = '  "use strict";'
if s.count(needle) != 1:
    raise SystemExit("Upstream portal bootstrap changed.")
s = s.replace(needle, needle + "\n" + prefix, 1)
replacements = [["function portalRowIsVisible(row) {","function portalRowIsVisible(row) {\n    const s = row.summary || {};\n    const t = Number(s.blockTime || row.blockTime || extractBlockTime(row.raw) || 0);\n    if (s.blockTimeEstimated || !(t > 0 && t >= ARCHIVE_LOW && t < ARCHIVE_HIGH)) return false;"],["const activeAccount = window.CHISEL_ACTIVE_ACCOUNT;","const activeAccount = null;"],["state.personalAccount = loadPersonalAccount();","state.personalAccount = null;"],["function restoreRecentPolygon() {","function restoreRecentPolygon() {\n    return; // Archive does not restore the live wallet feed."],["async function receiveIdentityAccounts(event) {","async function receiveIdentityAccounts(event) {\n    return; // Archive does not automatically import identity history."],["function receiveMainThunderwordAccount(event) {","function receiveMainThunderwordAccount(event) {\n    return; // Archive does not automatically import account history."],["const PORTAL_PERSONAL_ACCOUNT_STORAGE_KEY = \"chisel.portal.personalAccount.v1\";","const PORTAL_PERSONAL_ACCOUNT_STORAGE_KEY = ARCHIVE_NAMESPACE + \".personalAccount.v1\";"],["const RECENT_POLYGON_KEY = \"chisel.portal.recentPolygonHash.v1\";","const RECENT_POLYGON_KEY = ARCHIVE_NAMESPACE + \".recentPolygonHash.v1\";"]]
for old, new in replacements:
    if s.count(old) != 1:
        raise SystemExit("Upstream archive isolation patch no longer matches: " + old)
    s = s.replace(old, new, 1)
s = s.replace('"chisel.portal.pageSize.v1"', 'ARCHIVE_NAMESPACE + ".pageSize.v2"')
# Never restore an outdated archive display cache ahead of the local catalog.
if s.count("function restoreRecentFeed() {") != 1:
    raise SystemExit("Upstream archive startup changed.")
s = s.replace("function restoreRecentFeed() {", "function restoreRecentFeed() {\n    return; // Archive startup always uses its published catalog.", 1)
# The full local catalog is already available as a compact static script.
if s.count("function ensureStarterDataset() {") != 1:
    raise SystemExit("Upstream starter changed.")
s = s.replace("function ensureStarterDataset() {", "function ensureStarterDataset() {\n    return Promise.resolve(null); // No global starter in archive.", 1)
if s.count('baseUrl:"./data-bundled/",sourceLabel:"bundled first page"') != 1:
    raise SystemExit("Upstream first page changed.")
s = s.replace('baseUrl:"./data-bundled/",sourceLabel:"bundled first page"',
              'baseUrl:new URL("./data/",window.location.href).href,sourceLabel:"archive catalog"', 1)
s = re.sub(r"(data-bundled/portal-first-page\.js\?rev=)[A-Za-z0-9_-]+",
           lambda match: match.group(1) + catalog_rev, s)
s = s.replace('loadConfiguredStaticDatasets({ quiet: true })',
              'loadConfiguredStaticDatasets({ quiet: true, refresh: true })')
portal.write_text(s)
# Clear the global default input even before asynchronous config has loaded.
page = out / "index.html"
html = page.read_text()
label = "Chisel " + (m.group(1) if m else "Legacy" if name.lower() == "chisel_legacy" else "Archive")
html = html.replace("<h1>Chisel</h1>", "<h1>" + label + "</h1>", 1)
html = html.replace('value="https://rigler.org/chisel_data/"', 'value=""', 1)
html = re.sub(r'(<script src="chisel\.portal\.js\?rev=)[^"]+', r'\g<1>archive-isolation-v2-curated', html)
page.write_text(html)
worker = out / "service-worker.js"
worker.write_text(worker.read_text().replace("-shell-v71", "-shell-v71-isolation1"))

# Keep browser tabs short and archive-specific, including after app startup.
tab_title = m.group(1) if m else "Legacy" if name.lower() == "chisel_legacy" else "Template"
page = out / "index.html"
html, count = re.subn(r"<title>[^<]*</title>", "<title>" + tab_title + "</title>", page.read_text())
if count != 1:
    raise SystemExit("Upstream HTML title changed.")
app = out / "app.js"
js = app.read_text()
old_title = 'document.title = "Chisel " + APP_VERSION;'
if js.count(old_title) != 1:
    raise SystemExit("Upstream application title changed.")
app.write_text(js.replace(old_title, "document.title = " + json.dumps(tab_title) + ";", 1))
# Update both the HTML and service-worker asset revision to avoid stale app.js.
worker = out / "service-worker.js"
sw = worker.read_text()
asset = r"(app\.js\?rev=)([A-Za-z0-9_-]+)"
html, html_count = re.subn(asset, r"\g<1>\g<2>-archive-tab-v2", html)
sw, sw_count = re.subn(asset, r"\g<1>\g<2>-archive-tab-v2", sw)
if html_count != 1 or sw_count != 1:
    raise SystemExit("Upstream app asset revision changed.")
sw, count = re.subn(r"(const CACHE = '[^']+)(';)", r"\g<1>-tab-v2-curated\g<2>", sw)
if count != 1:
    raise SystemExit("Upstream cache declaration changed.")
# The current core initializes the badge and title before app.js.
release = out / "chisel.version.js"
if release.exists():
    js = release.read_text()
    old = "document.title = 'Chisel ' + version;"
    if js.count(old) != 1:
        raise SystemExit("Upstream release title changed.")
    release.write_text(js.replace(old, "document.title = " + json.dumps(tab_title) + ";", 1))
    # The pinned core commit is the cache revision; never invent an archive release.
    for asset_name in ("chisel.version.js", "app.js", "chisel.portal.js", "chisel.portal.store.js"):
        asset_pattern = r"(" + re.escape(asset_name) + r"\?rev=)[A-Za-z0-9_-]+"
        revision = lambda match: match.group(1) + cfg["core"]["ref"][:12]
        html = re.sub(asset_pattern, revision, html)
        sw = re.sub(asset_pattern, revision, sw)
    sw = re.sub(r"(const CACHE = '[^']+)(';)", lambda match: match.group(1) + "-" + cfg["core"]["ref"][:12] + match.group(2), sw)
# Keep modified portal and startup catalog cache keys consistent.
html = re.sub(r"(chisel\.portal\.js\?rev=)[A-Za-z0-9_-]+",
              lambda match: match.group(1) + catalog_rev, html)
sw = re.sub(r"((?:chisel\.portal\.js|data-bundled/portal-first-page\.js)\?rev=)[A-Za-z0-9_-]+",
            lambda match: match.group(1) + catalog_rev, sw)
sw = re.sub(r"(const CACHE = '[^']+)(';)", lambda match: match.group(1) + "-" + catalog_rev + "-archive3" + match.group(2), sw)
page.write_text(html)
worker.write_text(sw)

# Revise patched assets consistently with the pinned release.
revision = cfg["core"]["ref"][:12] + "-archive"
for filename in ("index.html", "service-worker.js"):
    target = out / filename
    source = target.read_text()
    source = re.sub(r"((?:chisel\.portal(?:\.store)?|chisel\.bundle)\.js\?rev=)[A-Za-z0-9_-]+",
                    lambda match: match.group(1) + revision, source)
    target.write_text(source)
