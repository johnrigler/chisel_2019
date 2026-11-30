#!/usr/bin/env python3
"""Rank BSV transaction JSON files by file size and promote the largest."""
import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "data" / "transactions" / "bsv"
TX = re.compile(r"[0-9a-f]{64}\.json")

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--top", type=int, default=100,
                   help="maximum number of ranked records (default: 100)")
    p.add_argument("--min-bytes", type=int, default=0,
                   help="minimum JSON file size in bytes")
    p.add_argument("--apply", action="store_true", help="actually move files and remove sharded duplicates")
    args = p.parse_args()
    if args.top < 1 or args.min_bytes < 0:
        p.error("--top must be positive and --min-bytes nonnegative")
    if not ROOT.is_dir():
        p.error(f"missing directory: {ROOT}")

    records = []
    seen = set()
    duplicates = []
    for path in ROOT.glob("*.json"):
        if TX.fullmatch(path.name) and path.is_file() and not path.is_symlink():
            records.append((path.stat().st_size, path))
            seen.add(path.name)
    for shard in sorted(ROOT.iterdir()):
        if not re.fullmatch(r"[0-9a-f]{2}", shard.name) or not shard.is_dir() or shard.is_symlink():
            continue
        for path in shard.glob("*.json"):
            if not TX.fullmatch(path.name) or path.name[:2] != shard.name or not path.is_file() or path.is_symlink():
                continue
            if path.name in seen:
                duplicates.append(path)
                continue
            seen.add(path.name)
            records.append((path.stat().st_size, path))

    for path in duplicates:
        print(f"{'Removing' if args.apply else 'Would remove'} duplicate: {path.relative_to(ROOT)}")
        if args.apply:
            path.unlink()
    print(f"Found {len(duplicates):,} duplicate transactions.")

    records.sort(key=lambda item: (-item[0], item[1].name))
    selected = [(size, path) for size, path in records if size >= args.min_bytes][:args.top]
    print(f"Scanned {len(records):,} transactions; selected {len(selected):,}")
    print("Rank       Bytes  Status       TXID")
    moved = 0
    for rank, (size, path) in enumerate(selected, 1):
        dest = ROOT / path.name
        if path == dest:
            status = "promoted"
        else:
            if dest.exists() or dest.is_symlink():
                p.error(f"destination already exists: {dest}")
            if args.apply:
                path.rename(dest)
                moved += 1
                status = "moved"
            else:
                status = "would move"
        print(f"{rank:4d} {size:11,d}  {status:11s}  {path.stem}")
    if args.apply:
        print(f"Moved {moved:,} files. Review with git status --short.")
    else:
        print("Preview only. Add --apply to move selected files.")

if __name__ == "__main__":
    main()
