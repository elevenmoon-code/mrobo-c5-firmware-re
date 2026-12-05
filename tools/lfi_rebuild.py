"""Rebuild an LFI firmware image with arbitrary (variable-length) file sizes.

Unlike lfi_repack.py (same-size in-place replacement), this tool re-lays-out the
whole payload area: files are written in directory order at 512-byte aligned
offsets, directory entries are rewritten (offset/size/checksum), then the
directory checksum and header checksum are recomputed.

NOTE: changing the image size changes the LFI's total length. The NAND layout
declared in BREC (firmware_sectors) will no longer match, so a re-laid-out image
is a *research artifact* until the BREC/flash path is understood. Same-size
round-trip should reproduce the original layout exactly.

Usage:
  python lfi_rebuild.py <src_lfi> <out_lfi> [--replace NAME=FILE ...]
  python lfi_rebuild.py <src_lfi> --verify
"""
from __future__ import annotations

import argparse
import struct
from pathlib import Path

MAGIC = 0x0FF0AA55
DIR_START, DIR_END = 0x200, 0x2000
PAYLOAD_START = 0x2000
ALIGN = 512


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
        out.append({"index": i, "dir": o, "name": name,
                    "offset": off, "size": size})
    return out


def verify(b: bytes) -> bool:
    if len(b) < PAYLOAD_START:
        return False
    ok = b[0:4] == struct.pack("<I", MAGIC)
    ok &= u16(b, 0x1FE) == sum16(b[:0x1FE])
    ok &= u32(b, 0x10) == sum32(b[DIR_START:DIR_END])
    for e in entries(b):
        o = e["dir"]
        if e["offset"] < PAYLOAD_START or e["offset"] % ALIGN:
            ok = False
        blob = b[e["offset"]:e["offset"] + e["size"]]
        if len(blob) != e["size"] or sum32(blob) != u32(b, o + 0x1C):
            ok = False
            print(f"bad entry: {e['name']}")
    return bool(ok)


def rebuild(src: bytes, replacements: dict[str, bytes], pad: int = 0xFF):
    if src[0:4] != struct.pack("<I", MAGIC):
        raise SystemExit("not an LFI image")
    ents = entries(src)
    header = bytearray(src[:PAYLOAD_START])
    payload = bytearray()
    notes = []
    for e in ents:
        blob = replacements.get(e["name"].upper())
        if blob is None:
            blob = src[e["offset"]:e["offset"] + e["size"]]
        else:
            notes.append(f"replace {e['name']}: {e['size']} -> {len(blob)} bytes")
        # pad payload to alignment
        cur = PAYLOAD_START + len(payload)
        if cur % ALIGN:
            payload.extend(b"\x00" * (ALIGN - cur % ALIGN))
        sector = (PAYLOAD_START + len(payload)) // ALIGN
        struct.pack_into("<I", header, e["dir"] + 0x10, sector)
        struct.pack_into("<I", header, e["dir"] + 0x14, len(blob))
        struct.pack_into("<I", header, e["dir"] + 0x1C, sum32(blob))
        payload.extend(blob)
    # final alignment
    if (PAYLOAD_START + len(payload)) % ALIGN:
        payload.extend(b"\x00" * (ALIGN - (PAYLOAD_START + len(payload)) % ALIGN))
    img = bytearray(header) + payload
    struct.pack_into("<I", img, 0x10, sum32(bytes(img[DIR_START:DIR_END])))
    struct.pack_into("<H", img, 0x1FE, sum16(bytes(img[:0x1FE])))
    return bytes(img), notes


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--replace", action="append", default=[])
    ap.add_argument("--verify", action="store_true")
    args = ap.parse_args()
    src = Path(args.src).read_bytes()

    if args.verify:
        print("valid LFI:", verify(src))
        return 0 if verify(src) else 1

    repl = {}
    for item in args.replace:
        name, _, path = item.partition("=")
        repl[name.upper()] = Path(path).read_bytes()
    if not args.out:
        raise SystemExit("output path required")
    img, notes = rebuild(src, repl)
    for n in notes:
        print(n)
    Path(args.out).write_bytes(img)
    print(f"image: {len(src)} -> {len(img)} bytes")
    print("valid LFI after rebuild:", verify(img))
    print("written:", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
