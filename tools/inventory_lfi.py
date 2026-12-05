"""Parse an Actions LFI firmware image (magic 0x0FF0AA55) into a verified inventory.

LFI layout (from actions_flash fwhelper/main.c):

  0x000  u32  magic 0x0FF0AA55
  0x004  16B  version string, NUL padded (this device: "1.101.56")
  0x010  u32  directory checksum
  0x1FE  u16  header checksum (sum16 of the first 0x1FE bytes)
  0x200  directory: up to 0x1E00/0x20 = 240 entries, 0x20 bytes each
          +0x00 11B  8.3 file name, space padded
          +0x10 u32  file offset in 512-byte sectors
          +0x14 u32  file size in bytes
          +0x1C u32  file checksum (sum32 of the file bytes)

A file that starts with 'yqhx' at +4 is a loadable module; its header is
decoded by scan_yqhx() in fwhelper/main.c.

Usage:
  python inventory_lfi.py <firmware.bin> [--json out.json] [--extract dir]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
from pathlib import Path

MAGIC = 0x0FF0AA55
YQHX_MAGIC = 0x78687179  # "yqhx" little endian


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


def u32(buf: bytes, off: int) -> int:
    return struct.unpack_from("<I", buf, off)[0]


def u16(buf: bytes, off: int) -> int:
    return struct.unpack_from("<H", buf, off)[0]


def yqhx_info(blob: bytes) -> dict | None:
    if len(blob) < 0x40 or u32(blob, 4) != YQHX_MAGIC:
        return None
    info = {
        "version": f"{blob[2]}.{blob[3]}",
        "type_byte": f"0x{blob[0]:02x}",
        "type_char": chr(blob[0]) if 0x41 <= blob[0] <= 0x5A else None,
        "group": blob[1],
        "code": {"offset": u32(blob, 8), "size": u32(blob, 0xC), "base": u32(blob, 0x10)},
    }
    if u32(blob, 0x18):
        info["data"] = {"offset": u32(blob, 0x14), "size": u32(blob, 0x18),
                        "base": u32(blob, 0x1C)}
    if u32(blob, 0x20):
        info["bss"] = {"size": u32(blob, 0x20), "base": u32(blob, 0x24)}
    info["init"] = f"0x{u32(blob, 0x28):x}"
    info["exit"] = f"0x{u32(blob, 0x2C):x}"
    info["export"] = f"0x{u32(blob, 0x3C):x}"
    if u32(blob, 0x34):
        info["extra"] = {"offset": u32(blob, 0x30), "size": u32(blob, 0x34)}
    return info


def parse_directory(buf: bytes) -> tuple[list[dict], list[str]]:
    files = []
    problems = []
    for off in range(0x200, 0x2000, 0x20):
        if not buf[off]:
            break
        raw_name = buf[off:off + 11]
        bad = [b for b in raw_name if b < 0x20 or b >= 0x7F]
        if bad:
            problems.append(f"0x{off:x}: invalid name bytes {bad}")
            continue
        name = raw_name[:8].decode("ascii").rstrip() + "." + raw_name[8:].decode("ascii").rstrip()
        name = name.rstrip(".")
        sec = u32(buf, off + 0x10)
        size = u32(buf, off + 0x14)
        chk = u32(buf, off + 0x1C)
        file_off = sec << 9
        entry = {"dir_offset": f"0x{off:x}", "name": name, "offset": file_off,
                 "sectors": sec, "size": size, "checksum_stored": f"0x{chk:08x}"}
        if file_off + size > len(buf):
            entry["error"] = "data outside image"
            problems.append(f"{name}: outside image")
            files.append(entry)
            continue
        blob = buf[file_off:file_off + size]
        entry["sha256"] = hashlib.sha256(blob).hexdigest()
        entry["checksum_calc"] = f"0x{sum32(blob):08x}"
        entry["checksum_ok"] = sum32(blob) == chk
        if not entry["checksum_ok"]:
            problems.append(f"{name}: checksum mismatch")
        info = yqhx_info(blob)
        if info:
            entry["yqhx"] = info
        files.append(entry)
    return files, problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--json")
    ap.add_argument("--extract")
    args = ap.parse_args()

    path = Path(args.image)
    buf = path.read_bytes()
    result: dict = {
        "image": str(path),
        "bytes": len(buf),
        "sha256": hashlib.sha256(buf).hexdigest(),
        "magic": f"0x{u32(buf, 0):08x}",
    }
    if u32(buf, 0) != MAGIC:
        result["error"] = "wrong magic"
        print(json.dumps(result, indent=2))
        return 1

    result["lfi_version"] = buf[4:20].split(b"\0")[0].decode("ascii", "replace")
    result["header_checksum"] = {
        "stored": f"0x{u16(buf, 0x1FE):04x}",
        "calculated": f"0x{sum16(buf[:0x1FE]):04x}",
    }
    result["header_checksum_ok"] = u16(buf, 0x1FE) == sum16(buf[:0x1FE])
    dir_chk = u32(buf, 0x10)
    dir_calc = sum32(buf[0x200:0x200 + 0x1E00])
    result["dir_checksum"] = {"stored": f"0x{dir_chk:08x}",
                              "calculated": f"0x{dir_calc:08x}"}
    result["dir_checksum_ok"] = dir_chk == dir_calc

    files, problems = parse_directory(buf)
    result["file_count"] = len(files)
    result["files"] = files
    result["problems"] = problems

    by_ext: dict[str, list[str]] = {}
    for f in files:
        ext = f["name"].rsplit(".", 1)[-1]
        by_ext.setdefault(ext, []).append(f["name"])
    result["by_extension"] = {k: {"count": len(v), "files": v}
                              for k, v in sorted(by_ext.items())}
    modules = [f for f in files if "yqhx" in f]
    groups: dict[int, int] = {}
    for m in modules:
        groups[m["yqhx"]["group"]] = groups.get(m["yqhx"]["group"], 0) + 1
    result["yqhx_modules"] = {
        "count": len(modules),
        "by_group": dict(sorted(groups.items())),
        "by_type": {},
    }
    types: dict[str, int] = {}
    for m in modules:
        t = m["yqhx"]["type_char"] or m["yqhx"]["type_byte"]
        types[t] = types.get(t, 0) + 1
    result["yqhx_modules"]["by_type"] = types

    if args.extract:
        out = Path(args.extract)
        out.mkdir(parents=True, exist_ok=True)
        for f in files:
            target = out / f["name"]
            target.write_bytes(buf[f["offset"]:f["offset"] + f["size"]])
        result["extracted_to"] = str(out)

    text = json.dumps(result, indent=2, ensure_ascii=False)
    if args.json:
        Path(args.json).write_text(text + "\n", encoding="utf-8")
    print(f"image={path.name} bytes={len(buf)} lfi_version={result['lfi_version']} "
          f"header_ok={result['header_checksum_ok']} dir_ok={result['dir_checksum_ok']} "
          f"files={len(files)} modules={len(modules)} problems={len(problems)}")
    if problems:
        print("PROBLEMS:", *problems, sep="\n  ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
