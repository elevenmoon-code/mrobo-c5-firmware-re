"""Tolerant RU3 .STY resource scanner.

The record table in the large STY files (COMMON/MUSIC/SETTING/...) does not
behave like a single contiguous table: parts of it decode as valid records and
parts drift into pixel data. Instead of stopping at the first bad record, this
tool validates every 16-byte slot independently and keeps the ones that
provably describe an RGB565 bitmap:

    kind == 2, size == width*height*2, offset+size <= filesize,
    0 < width <= 640, 0 < height <= 640

It also deduplicates by SHA-256 so repeated theme variants (green/gray/pink/red)
do not bloat the output.

Usage:
  python sty_scan.py <unpacked_dir> [--outdir DIR] [--json out.json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import zlib
from pathlib import Path

RECORD_START = 0x400
RECORD_SIZE = 16


def u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def parse_container(b: bytes) -> dict | None:
    if len(b) < 0x400 or b[:3] != b"RU3":
        return None
    return {
        "revision": b[3],
        "record_count": u32(b, 4),
        "field_08": u32(b, 8),
        "version": b[0x0C:0x10].decode("latin1"),
        "record_start": u32(b, 0x10) or RECORD_START,
    }


def valid_record(b: bytes, o: int) -> dict | None:
    if o + RECORD_SIZE > len(b):
        return None
    off = u32(b, o)
    size = u32(b, o + 4)
    kind = u16(b, o + 8)
    w = u16(b, o + 0x0A)
    h = u16(b, o + 0x0C)
    if kind != 2:
        return None
    if not (0 < w <= 640 and 0 < h <= 640):
        return None
    if size != w * h * 2:
        return None
    if off + size > len(b) or off < 0x400:
        return None
    return {"offset": off, "size": size, "width": w, "height": h,
            "kind": kind, "flags": u16(b, o + 0x0E)}


def rgb565_to_rgb888(data: bytes, width: int, height: int) -> bytes:
    out = bytearray(width * height * 3)
    n = min(len(data) // 2, width * height)
    for i in range(n):
        v = data[i * 2] | (data[i * 2 + 1] << 8)
        out[i * 3] = ((v >> 11) & 0x1F) * 255 // 31
        out[i * 3 + 1] = ((v >> 5) & 0x3F) * 255 // 63
        out[i * 3 + 2] = (v & 0x1F) * 255 // 31
    return bytes(out)


def write_png(path: Path, rgb: bytes, width: int, height: int) -> None:
    raw = bytearray()
    stride = width * 3
    for y in range(height):
        raw.append(0)
        raw.extend(rgb[y * stride:(y + 1) * stride])

    def chunk(tag, payload):
        return (struct.pack(">I", len(payload)) + tag + payload
                + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF))

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    path.write_bytes(png)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--outdir")
    ap.add_argument("--json")
    args = ap.parse_args()
    root = Path(args.root)
    outdir = Path(args.outdir) if args.outdir else None

    report = {}
    total_valid = total_dup = 0
    for p in sorted(root.glob("*.STY")):
        b = p.read_bytes()
        info = parse_container(b)
        if not info:
            continue
        slots = []
        limit = min(len(b), RECORD_START + max(info["record_count"], 1) * RECORD_SIZE + 0x2000)
        for o in range(info["record_start"], limit, RECORD_SIZE):
            rec = valid_record(b, o)
            if rec:
                rec["slot"] = (o - info["record_start"]) // RECORD_SIZE
                rec["table_offset"] = o
                rec["sha256"] = hashlib.sha256(b[rec["offset"]:rec["offset"] + rec["size"]]).hexdigest()
                slots.append(rec)
        # dedupe
        seen = {}
        uniq = []
        for rec in slots:
            if rec["sha256"] in seen:
                total_dup += 1
                continue
            seen[rec["sha256"]] = rec
            uniq.append(rec)
        total_valid += len(slots)
        report[p.name] = {
            "bytes": len(b), "header": info,
            "valid_records": len(slots), "unique": len(uniq),
            "records": slots,
        }
        print(f"{p.name:14s} count={info['record_count']:4d} valid={len(slots):4d} "
              f"unique={len(uniq):4d}")
        if outdir:
            d = outdir / p.stem.lower()
            d.mkdir(parents=True, exist_ok=True)
            stem = p.stem.lower()
            for rec in uniq:
                blob = b[rec["offset"]:rec["offset"] + rec["size"]]
                png = d / f"{stem}_{rec['slot']:03d}_{rec['width']}x{rec['height']}.png"
                write_png(png, rgb565_to_rgb888(blob, rec["width"], rec["height"]),
                          rec["width"], rec["height"])

    print(f"\nTOTAL valid bitmaps={total_valid} unique={total_valid - total_dup} "
          f"dups={total_dup}")
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=2), encoding="utf-8")
        print("written:", args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
