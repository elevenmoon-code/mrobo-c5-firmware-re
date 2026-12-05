"""Patch a single language string inside a RU3 .STY file.

STY kind=1 records are language string tables: payload = array of
{u32 offset, u32 size} entries pointing at NUL-terminated UTF-16LE strings.

This tool rewrites one string **in place** without changing the file size:
the new text is written as UTF-16LE + NUL and zero-padded to the slot size.
If the encoded text does not fit, the tool refuses.

Usage:
  python sty_patch.py <file.STY> --lang 19 --index 0 --text "新的文字" --out out.STY
  python sty_patch.py <file.STY> --lang 19 --list
"""
from __future__ import annotations

import argparse
import struct
from pathlib import Path

RECORD_START = 0x400
RECORD_SIZE = 16


def u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def entries(b: bytes, start: int, count: int):
    for i in range(count):
        o = start + i * RECORD_SIZE
        if o + RECORD_SIZE > len(b):
            return
        yield i, u32(b, o), u32(b, o + 4), u16(b, o + 8)


def string_slots(b: bytes, record_index: int):
    """Return [(string_file_offset, slot_size)] for a kind=1 record."""
    start = u32(b, 0x10) or RECORD_START
    o = start + record_index * RECORD_SIZE
    off = u32(b, o)
    size = u32(b, o + 4)
    pairs = []
    p = off
    while p + 8 <= off + size:
        s_off = u32(b, p)
        s_size = u32(b, p + 4)
        if s_off + s_size > len(b) or s_size == 0:
            break
        pairs.append((s_off, s_size))
        p += 8
        if len(pairs) > 20000:
            break
    return pairs


def decode(b: bytes, s_off: int, s_size: int) -> str:
    raw = b[s_off:s_off + s_size].split(b"\x00\x00")[0]
    if len(raw) % 2:
        raw = raw[:-1]
    try:
        return raw.decode("utf-16le")
    except UnicodeDecodeError:
        return raw.decode("utf-16le", "replace")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("sty")
    ap.add_argument("--lang", type=int, required=True, help="language slot (0-27)")
    ap.add_argument("--index", type=int, help="string index inside the table")
    ap.add_argument("--text")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--out")
    args = ap.parse_args()

    b = bytearray(Path(args.sty).read_bytes())
    if b[:3] != b"RU3":
        raise SystemExit("not a RU3 STY")
    pairs = string_slots(bytes(b), args.lang)
    if not pairs:
        raise SystemExit(f"no kind=1 table at record {args.lang}")

    if args.list:
        for i, (off, size) in enumerate(pairs[:60]):
            print(f"  [{i:3d}] off=0x{off:06x} size=0x{size:02x} {decode(b, off, size)!r}")
        return 0

    if args.index is None or args.text is None or not args.out:
        raise SystemExit("--index/--text/--out required unless --list")
    if not (0 <= args.index < len(pairs)):
        raise SystemExit(f"index out of range (0..{len(pairs)-1})")
    off, size = pairs[args.index]
    old = decode(b, off, size)
    data = args.text.encode("utf-16le") + b"\x00\x00"
    if len(data) > size:
        raise SystemExit(f"text too long: {len(data)} > {size} bytes")
    b[off:off + size] = data + b"\x00" * (size - len(data))
    Path(args.out).write_bytes(bytes(b))
    print(f"{Path(args.sty).name} lang={args.lang} [{args.index}]: {old!r} -> {args.text!r}")
    print(f"wrote {args.out} (size unchanged: {len(b)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
