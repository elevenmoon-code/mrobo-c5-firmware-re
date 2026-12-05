"""Repack an Actions LFI firmware image after replacing files inside it.

Layout (verified against fwhelper/main.c and the mrobo C5 dump):

  0x000  u32 magic 0x0FF0AA55
  0x004  16B version string
  0x010  u32 directory checksum = sum32(bytes 0x200..0x2000)
  0x1FE  u16 header checksum   = sum16(bytes 0x000..0x1FE)
  0x200  directory: 240 x 32-byte entries
           +0x00 11B 8.3 name, +0x10 u32 offset(sectors), +0x14 u32 size,
           +0x1C u32 file checksum = sum32(file bytes)
  0x2000 payload

This tool replaces files **without changing their sizes** (the safe path: no
relocation, no directory rewrite), then recomputes:
  * per-file checksum in the directory entry,
  * directory checksum in the header,
  * header checksum.

Usage:
  python lfi_repack.py <lfi_in> <lfi_out> --replace NAME=FILE [--replace ...]
  python lfi_repack.py <lfi_in> --verify
"""
from __future__ import annotations

import argparse
import struct
from pathlib import Path

MAGIC = 0x0FF0AA55
DIR_START, DIR_END = 0x200, 0x2000
PAYLOAD_START = 0x2000


def sum16(buf: bytes) -> int:
    total = 0
    for i in range(0, len(buf) & ~1, 2):
        total += struct.unpack_from("<H", buf, i)[0]
    return total & 0xFFFF


def sum32(buf: bytes) -> int:
    total = 0
    for i in range(0, len(buf) & ~3, 4):
        total += struct.unpack_from("<I", buf, i)[0]
    return total & 0xFFFFFFFF


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def entries(b: bytes):
    out = []
    for i in range(240):
        o = DIR_START + i * 32
        if not b[o]:
            break
        raw = b[o:o + 11].decode("latin1")
        name = raw[:8].rstrip() + "." + raw[8:].rstrip()
        off = u32(b, o + 0x10) << 9
        size = u32(b, o + 0x14)
        chk = u32(b, o + 0x1C)
        out.append({"index": i, "dir": o, "name": name,
                    "offset": off, "size": size, "checksum": chk})
    return out


def verify(b: bytes) -> bool:
    ok = b[0:4] == struct.pack("<I", MAGIC)
    ok &= (u16(b, 0x1FE) == sum16(b[:0x1FE]))
    ok &= (u32(b, 0x10) == sum32(b[DIR_START:DIR_END]))
    for e in entries(b):
        blob = b[e["offset"]:e["offset"] + e["size"]]
        if len(blob) != e["size"] or sum32(blob) != e["checksum"]:
            ok = False
            print(f"bad checksum: {e['name']}")
    return bool(ok)


def repack(src: bytes, replacements: dict[str, bytes]) -> tuple[bytes, list[str]]:
    b = bytearray(src)
    if b[0:4] != struct.pack("<I", MAGIC):
        raise SystemExit("not an LFI image")
    notes = []
    by_name = {e["name"]: e for e in entries(bytes(b))}
    for name, blob in replacements.items():
        e = by_name.get(name.upper())
        if e is None:
            notes.append(f"skip: {name} not in image")
            continue
        if len(blob) != e["size"]:
            notes.append(f"skip: {name} size {len(blob)} != {e['size']} (relocation not supported)")
            continue
        b[e["offset"]:e["offset"] + e["size"]] = blob
        notes.append(f"replaced: {name}")
    # recompute per-file checksums
    for e in entries(bytes(b)):
        blob = bytes(b[e["offset"]:e["offset"] + e["size"]])
        struct.pack_into("<I", b, e["dir"] + 0x1C, sum32(blob))
    # directory checksum then header checksum
    struct.pack_into("<I", b, 0x10, sum32(bytes(b[DIR_START:DIR_END])))
    struct.pack_into("<H", b, 0x1FE, sum16(bytes(b[:0x1FE])))
    return bytes(b), notes


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--replace", action="append", default=[],
                    help="NAME=path/to/new_file (same size as the original)")
    ap.add_argument("--verify", action="store_true")
    args = ap.parse_args()
    src = Path(args.src).read_bytes()

    if args.verify:
        print("valid LFI:", verify(src))
        return 0 if verify(src) else 1

    repl = {}
    for item in args.replace:
        name, _, path = item.partition("=")
        repl[name] = Path(path).read_bytes()
    if not args.out:
        raise SystemExit("output path required when replacing")
    out, notes = repack(src, repl)
    for n in notes:
        print(n)
    Path(args.out).write_bytes(out)
    print("valid LFI after repack:", verify(out))
    print("written:", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
