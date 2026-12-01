# Chisel 2019

Year-partitioned public Chisel transaction archive. Records are assigned by UTC block timestamp, not discovery date. The initial BSV import preserves the original provider responses and flags incomplete payloads; it is not a complete chain scan. Source copies remain in the main Chisel repository during migration.

## Reconcile historical metadata

The relocated canonical raw transactions are under `data/transactions/`.
`chisel_data/` is staging/reference metadata, not a published data root.
Run from this checkout with Python 3.9 or newer:

```sh
python3 reconcile.py
python3 reconcile.py --apply
git add data/index/portal.index.json data/manifest.json
git commit -m "Reconcile 2019 archive metadata"
git push
```

The script retains the largest 100 dated promoted BSV transactions plus the
original historical selections, matches metadata by currency and TXID, and
repairs raw paths. It does not move raw files, import cross-year SQLite
records, or publish the staging directory. The generated catalog is then
used directly by the Pages build. Review the printed counts and errors.

## Recover media from reconciled transactions

```sh
python3 enrich.py
python3 enrich.py --apply
git add data/assets data/index/portal.index.json
git commit -m "Recover 2019 media"
git push
```

The extractor reads only transactions selected in the reconciled catalog.
It handles OP_RETURN media (using extract.py) and candidate JPEG/PNG streams
stored across contiguous P2PKH output hashes. It saves recovered bytes and
SHA-256 metadata in data/assets/bsv/<txid>/ and records recoveredMedia in the
catalog. Images are checked for file markers, not fully decoded. Existing
curated/ assets are untouched; recoverable copies can be regenerated in the
published location. Truncated records may require complete raw transactions.

## Partition historical BSV portal snapshots by year

```sh
python3 partition_portal.py
python3 partition_portal.py --apply
git add metadata/bsv/portal/2019
git commit -m "Partition historical BSV metadata for 2019"
git push
```

The script filters records by UTC block timestamp, retains original metadata
and snapshot hashes, and adds localRawPath where the raw transaction exists.
It reports unique IDs, missing raw files, undated rows and counts by year.
It leaves the staging snapshots intact because they may contain other years.
Filtered snapshots are archival metadata outside the Pages data root, not
the small curated browser catalog. The same script can be copied to the
next annual checkout and will infer its year from the directory name.
