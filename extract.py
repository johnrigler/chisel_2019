#!/usr/bin/env python3
"""Extract media from promoted BSV transaction JSON; never modify source records."""
import argparse
import base64
import binascii
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "data" / "transactions" / "bsv"
DEST = ROOT / "curated" / "bsv"
TXID = re.compile(r"[0-9a-f]{64}")
MEDIA = {
    "image/jpeg": "jpg", "image/png": "png", "image/gif": "gif",
    "audio/mpeg": "mp3", "audio/mp4": "m4a", "audio/wav": "wav",
    "video/mp4": "mp4", "image/webp": "webp",
}

def pushes(script):
    """Parse push-only OP_RETURN (also OP_FALSE OP_RETURN). Reject truncation."""
    if script.startswith(b"\x00\x6a"):
        pos = 2
    elif script.startswith(b"\x6a"):
        pos = 1
    else:
        return None
    result = []
    while pos < len(script):
        n = script[pos]
        pos += 1
        if n in (76, 77, 78):
            width = {76: 1, 77: 2, 78: 4}[n]
            if pos + width > len(script):
                raise ValueError("truncated push length")
            n = int.from_bytes(script[pos:pos + width], "little")
            pos += width
        elif n > 75:
            raise ValueError("non-push opcode")
        if pos + n > len(script):
            raise ValueError(f"truncated push: expected {n}, have {len(script)-pos}")
        result.append(script[pos:pos + n])
        pos += n
    return result

def sniff(data):
    if data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n") and data.endswith(b"IEND\xaeB\x60\x82"):
        return "image/png"
    if data.startswith((b"GIF87a", b"GIF89a")) and data.endswith(b"\x3b"):
        return "image/gif"
    if data.startswith(b"RIFF") and len(data) >= 12:
        if int.from_bytes(data[4:8], "little") + 8 != len(data):
            return None
        return {b"WAVE": "audio/wav", b"WEBP": "image/webp"}.get(data[8:12])
    return None

def media(part):
    """Decode a supported base64 data URI, or detect raw image/container bytes."""
    match = re.fullmatch(rb"data:([a-zA-Z0-9.+/-]+);base64,(.*)", part, re.DOTALL)
    if match:
        mime = match[1].decode("ascii").lower()
        if mime not in MEDIA:
            return None
        data = base64.b64decode(match[2], validate=True)
        if mime.startswith("image/") or mime == "audio/wav":
            if sniff(data) != mime:
                raise ValueError("declared media type does not match file markers")
        if mime == "audio/mpeg" and not (data.startswith(b"ID3") or
                (len(data) > 1 and data[0] == 255 and data[1] & 224 == 224)):
            # Some historical records label MP4 audio as MPEG.
            if len(data) >= 12 and data[4:8] == b"ftyp":
                mime = "audio/mp4"
            else:
                raise ValueError("unrecognized MPEG audio header")
        if mime in ("audio/mp4", "video/mp4") and not (
                len(data) >= 12 and data[4:8] == b"ftyp"):
            raise ValueError("unrecognized MP4 header")
        return mime, data, "base64-data-uri"
    mime = sniff(part)
    if mime:
        return mime, part, "raw-push"
    return None

def process(path, preview):
    txid = path.stem
    tx = json.loads(path.read_text(encoding="utf-8"))
    if tx.get("txid") != txid:
        raise ValueError("TXID does not match filename")
    extracted = skipped = 0
    for index, out in enumerate(tx.get("vout", [])):
        n = out.get("n", index)
        if not isinstance(n, int) or n < 0:
            continue
        try:
            parts = pushes(bytes.fromhex(out.get("scriptPubKey", {}).get("hex", "")))
        except (ValueError, TypeError) as exc:
            print(f"SKIP {txid} vout {n}: {exc}")
            skipped += 1
            continue
        if parts is None:
            continue
        for i, part in enumerate(parts):
            try:
                found = media(part)
            except (ValueError, binascii.Error) as exc:
                print(f"SKIP {txid} vout {n} push {i}: {exc}")
                skipped += 1
                continue
            if found is None:
                continue
            mime, data, encoding = found
            name = f"vout-{n}-push-{i}"
            folder = DEST / txid
            target = folder / f"{name}.{MEDIA[mime]}"
            metadata = {
                "txid": txid, "source": path.relative_to(ROOT).as_posix(),
                "time": tx.get("time"), "blockheight": tx.get("blockheight"),
                "vout": n, "push": i, "mime": mime, "encoding": encoding,
                "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                "file": target.name,
            }
            print(f"{'WOULD EXTRACT' if preview else 'EXTRACT'} {target.relative_to(ROOT)} ({len(data):,} bytes)")
            if not preview:
                folder.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                (folder / f"{name}.json").write_text(
                    json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
            extracted += 1
    return extracted, skipped

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("txid", nargs="?", help="extract only this promoted TXID")
    parser.add_argument("--dry-run", action="store_true", help="do not write output")
    args = parser.parse_args()
    if not SOURCE.is_dir():
        parser.error(f"missing directory: {SOURCE}")
    if args.txid:
        if not TXID.fullmatch(args.txid):
            parser.error("expected a lowercase 64-character hexadecimal TXID")
        paths = [SOURCE / (args.txid + ".json")]
        if not paths[0].is_file():
            parser.error("promoted transaction not found")
    else:
        paths = sorted(p for p in SOURCE.glob("*.json") if TXID.fullmatch(p.stem))
    extracted = skipped = errors = 0
    for path in paths:
        try:
            a, b = process(path, args.dry_run)
            extracted += a
            skipped += b
        except (OSError, ValueError, TypeError) as exc:
            errors += 1
            print(f"ERROR {path.name}: {exc}")
    print(f"Scanned {len(paths)} records; extracted {extracted} media files; "
          f"skipped {skipped} incomplete/unsupported pushes; {errors} record errors.")
    return bool(errors)

if __name__ == "__main__":
    raise SystemExit(main())
