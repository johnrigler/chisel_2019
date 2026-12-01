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
