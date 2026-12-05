"""RU3 .STY resource container parser (Actions ATJ2157 firmware).

Format as recovered from the mrobo C5 V2-26-05-23 firmware and cross-checked
against six SanDisk Clip Sport .sty files (same container family):

  0x00  char[3]  "RU3"
  0x03  u8       container revision (observed 0x19)
  0x04  u32      record count
  0x08  u32      offset of the last data block (or end marker)
  0x0C  char[4]  version string "V100"
  0x10  u32      offset of the first record (always 0x400 here)
  0x14..0x3FF    (mostly zero; per-file tables live here, not decoded yet)
  0x400          records, 16 bytes each:
                   +0x00 u32 data offset
                   +0x04 u32 data size
                   +0x08 u16 kind      (2 = raw RGB565 bitmap, others TBD)
                   +0x0A u16 width
                   +0x0C u16 height
                   +0x0E u16 flags     (0 in every record seen so far)

For kind==2 the payload is width*height little-endian RGB565 pixels.

Usage:
  python sty_tool.py list <file.sty>
  python sty_tool.py extract <file.sty> <outdir> [--png]
  python sty_tool.py scan <dir-of-sty>
"""
from __future__ import annotations

import argparse
import struct
import zlib
from pathlib import Path

RECORD_START = 0x400
RECORD_SIZE = 16


def u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def parse(b: bytes) -> dict:
    info = {
        "bytes": len(b),
        "magic": b[0:3].decode("latin1"),
        "revision": b[3],
        "record_count": u32(b, 4),
        "field_08": u32(b, 8),
        "version": b[0x0C:0x10].decode("latin1"),
        "record_start": u32(b, 0x10),
        "records": [],
        "problems": [],
    }
    if info["magic"] != "RU3":
        info["problems"].append("bad magic")
        return info
    start = info["record_start"] or RECORD_START
    prev_off = -1
    for i in range(info["record_count"]):
        o = start + i * RECORD_SIZE
        if o + RECORD_SIZE > len(b):
            info["problems"].append(f"record {i} outside file")
            break
        rec = {
            "index": i,
            "offset": u32(b, o),
            "size": u32(b, o + 4),
            "kind": u16(b, o + 8),
            "width": u16(b, o + 0x0A),
            "height": u16(b, o + 0x0C),
            "flags": u16(b, o + 0x0E),
        }
        # A record is trusted only while the table stays coherent. Larger STY
        # files (COMMON/MUSIC/SETTING/...) run past their real record count
        # into pixel data; the valid prefix is still fully usable.
        if rec["offset"] < prev_off or rec["offset"] + rec["size"] > len(b):
            rec["error"] = "table drift: record does not validate"
            info["records"].append(rec)
            info["problems"].append(f"table drift at record {i}")
            info["valid_records"] = i
            break
        prev_off = rec["offset"]
        info["records"].append(rec)
    else:
        info["valid_records"] = info["record_count"]
    return info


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
    """Minimal PNG writer (RGB8, no interlace) so PIL is not required."""
    raw = bytearray()
    stride = width * 3
    for y in range(height):
        raw.append(0)
        raw.extend(rgb[y * stride:(y + 1) * stride])
    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (struct.pack(">I", len(payload)) + tag + payload
                + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF))
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    path.write_bytes(png)


def cmd_list(path: Path) -> int:
    b = path.read_bytes()
    info = parse(b)
    print(f"{path.name}: bytes=0x{info['bytes']:x} count={info['record_count']} "
          f"ver={info['version']} start=0x{info['record_start']:x} "
          f"problems={len(info['problems'])}")
    for rec in info["records"]:
        kind = "RGB565" if rec["kind"] == 2 else f"kind{rec['kind']}"
        print(f"  [{rec['index']:3d}] off=0x{rec['offset']:08x} size=0x{rec['size']:6x} "
              f"{kind:7s} {rec['width']:4d}x{rec['height']:<4d} flags=0x{rec['flags']:04x}"
              f"{'  !!' + rec['error'] if 'error' in rec else ''}")
    for p in info["problems"]:
        print("  PROBLEM:", p)
    return 0


def cmd_extract(path: Path, outdir: Path, want_png: bool) -> int:
    b = path.read_bytes()
    info = parse(b)
    outdir.mkdir(parents=True, exist_ok=True)
    stem = path.stem.lower()
    n_png = 0
    for rec in info["records"]:
        if "error" in rec:
            continue
        data = b[rec["offset"]:rec["offset"] + rec["size"]]
        base = outdir / f"{stem}_{rec['index']:03d}_k{rec['kind']}"
        if rec["kind"] == 2 and rec["width"] and rec["height"]:
            expect = rec["width"] * rec["height"] * 2
            if expect == rec["size"]:
                if want_png:
                    png = base.with_suffix(".png")
                    write_png(png, rgb565_to_rgb888(data, rec["width"], rec["height"]),
                              rec["width"], rec["height"])
                    n_png += 1
            else:
                base.with_suffix(".raw").write_bytes(data)
        else:
            base.with_suffix(".raw").write_bytes(data)
    print(f"{path.name}: extracted {len(info['records'])} records, {n_png} png")
    return 0


def cmd_scan(directory: Path) -> int:
    for path in sorted(directory.glob("*.STY")) + sorted(directory.glob("*.sty")):
        b = path.read_bytes()
        info = parse(b)
        kinds: dict[int, int] = {}
        for rec in info["records"]:
            kinds[rec["kind"]] = kinds.get(rec["kind"], 0) + 1
        print(f"{path.name:16s} bytes=0x{info['bytes']:07x} count={info['record_count']:4d} "
              f"valid={info.get('valid_records', 0):4d} "
              f"kinds={kinds} problems={len(info['problems'])}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_list = sub.add_parser("list")
    p_list.add_argument("file")
    p_ext = sub.add_parser("extract")
    p_ext.add_argument("file")
    p_ext.add_argument("outdir")
    p_ext.add_argument("--png", action="store_true")
    p_scan = sub.add_parser("scan")
    p_scan.add_argument("dir")
    args = ap.parse_args()
    if args.cmd == "list":
        return cmd_list(Path(args.file))
    if args.cmd == "extract":
        return cmd_extract(Path(args.file), Path(args.outdir), args.png)
    if args.cmd == "scan":
        return cmd_scan(Path(args.dir))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
