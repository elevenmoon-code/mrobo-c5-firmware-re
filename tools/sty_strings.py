"""Extract RU3 kind=1 language string tables from .STY files.

kind=1 record payload format (recovered from SETTING/BROWSER/COMMON/MUSIC):
  a contiguous array of {u32 offset, u32 size} pairs, where every entry is
  immediately followed by the next one (offset + size == next offset) and the
  referenced bytes are NUL-terminated UTF-16LE strings.

Each kind=1 record is one language / one string table; the record's table slot
index is the language index (28 languages observed in SETTING/COMMON/MUSIC).

Usage:
  python sty_strings.py <unpacked_dir> --json analysis/sty-strings.json --texts DIR
"""
from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path

RECORD_START = 0x400
RECORD_SIZE = 16


def u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def parse_string_table(b: bytes, off: int, size: int) -> list[str]:
    if off + size > len(b) or size < 8 or size > 0x100000:
        return []
    pairs = []
    o = off
    end = off + size
    while o + 8 <= end:
        sub_off = u32(b, o)
        sub_size = u32(b, o + 4)
        if not (0x200 <= sub_off < len(b)):
            break
        if not (0 < sub_size <= 0x4000):
            break
        if sub_off + sub_size > len(b):
            break
        pairs.append((sub_off, sub_size))
        o += 8
        if len(pairs) > 20000:
            break
    strings = []
    for sub_off, sub_size in pairs:
        blob = b[sub_off:sub_off + sub_size]
        text = blob.split(b"\x00\x00")[0]
        # trim an odd trailing NUL byte, then decode UTF-16LE
        if len(text) % 2:
            text = text[:len(text) - 1]
        try:
            s = text.decode("utf-16le")
        except UnicodeDecodeError:
            continue
        s = s.replace("\ufffd", "").strip("\x00").strip()
        if s:
            strings.append(s)
    return strings


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--json")
    ap.add_argument("--texts")
    args = ap.parse_args()
    root = Path(args.root)
    texts_dir = Path(args.texts) if args.texts else None

    report = {}
    for p in sorted(root.glob("*.STY")):
        b = p.read_bytes()
        if len(b) < 0x400 or b[:3] != b"RU3":
            continue
        count = u32(b, 4)
        start = u32(b, 0x10) or RECORD_START
        tables = []
        for i in range(count):
            o = start + i * RECORD_SIZE
            if o + RECORD_SIZE > len(b):
                break
            off = u32(b, o)
            size = u32(b, o + 4)
            kind = u16(b, o + 8)
            if kind != 1:
                continue
            strings = parse_string_table(b, off, size)
            if not strings:
                continue
            tables.append({"slot": i, "offset": off, "size": size,
                           "count": len(strings), "strings": strings})
        if not tables:
            continue
        report[p.name] = {"bytes": len(b), "tables": tables}
        print(f"{p.name:14s} string_tables={len(tables):3d} "
              f"strings_per_table={[t['count'] for t in tables[:6]]}"
              f"{' ...' if len(tables) > 6 else ''}")
        if texts_dir:
            d = texts_dir / p.stem.lower()
            d.mkdir(parents=True, exist_ok=True)
            for t in tables:
                out = d / f"lang_{t['slot']:02d}.txt"
                out.write_text("\n".join(t["strings"]), encoding="utf-8")

    total = sum(len(t["strings"]) for m in report.values() for t in m["tables"])
    print(f"\nmodules with string tables: {len(report)}; total strings: {total}")
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=2, ensure_ascii=False),
                                    encoding="utf-8")
        print("written:", args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
