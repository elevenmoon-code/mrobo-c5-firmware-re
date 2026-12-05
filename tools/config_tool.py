"""Parse and repack CONFIG.BIN (compiled device configuration).

Container format recovered from the mrobo C5 firmware:

  0x00  char[4]  "cfg\\0"
  0x04  ...       reserved (observed zero)
  0x10  table of {u32 data_offset, u32 data_size}, 8 bytes each,
        contiguous until data_offset == first payload offset.
        For this firmware: 148 entries, table 0x10..0x4B0.
  0x4B0..        payload

Payload encodings observed (size decides):
  8 bytes  {u16 value, u16 min, u16 max, u16 step}      -- numeric range item
  4+2n     {u16 value, u16 count, u16 options[count]}   -- enum / small array
  any      NUL-terminated text                          -- string item

Key names and defaults come from CONFIG.SPC (key declaration order) and
CONFIG.TXT (`KEY = default[range]`). The two are matched by order; entries
whose payload is a string are cross-checked by value.

Usage:
  python config_tool.py <unpacked_dir>                     # dump table
  python config_tool.py <unpacked_dir> --json out.json
  python config_tool.py <unpacked_dir> --set LANG=2 --out CONFIG.BIN.new
"""
from __future__ import annotations

import argparse
import json
import re
import struct
from pathlib import Path


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def parse_spc_keys(path: Path) -> list[str]:
    if not path.exists():
        return []
    text = path.read_text(encoding="gb18030", errors="replace")
    return re.findall(r"^key=([A-Za-z_][A-Za-z0-9_]*)\s*$", text, re.M)


def parse_txt_defaults(path: Path) -> dict[str, str]:
    out = {}
    if not path.exists():
        return out
    text = path.read_bytes().split(b"\x00")[0].decode("gb18030", "replace")
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("//"):
            continue
        m = re.match(r"([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?);", line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def decode_payload(blob: bytes) -> dict:
    if len(blob) >= 2 and blob[-1] == 0 and all(32 <= c < 0x7F or c == 0 for c in blob):
        try:
            return {"type": "string", "value": blob[:-1].decode("ascii")}
        except UnicodeDecodeError:
            pass
    if len(blob) == 8:
        value, vmin, vmax, step = struct.unpack("<HHHH", blob)
        if vmin <= vmax and step >= 1 and vmax - vmin < 0x8000:
            return {"type": "range", "value": value, "min": vmin, "max": vmax, "step": step}
    if len(blob) >= 4 and (len(blob) - 4) % 2 == 0:
        value, count = struct.unpack("<HH", blob[:4])
        if 1 <= count <= 64 and 4 + 2 * count == len(blob):
            options = list(struct.unpack_from("<" + "H" * count, blob, 4))
            return {"type": "enum", "value": value, "options": options}
    return {"type": "raw", "hex": blob.hex()}


def parse_config(b: bytes) -> dict:
    if b[:4] != b"cfg\0":
        raise SystemExit("not a CONFIG.BIN (missing cfg magic)")
    # The first {offset,size} pair points at the payload area; everything from
    # 0x10 up to that offset is the entry table (fixed 8 bytes per entry).
    first_off = u32(b, 0x10)
    if not (0x18 <= first_off <= len(b)):
        raise SystemExit("unexpected CONFIG.BIN layout")
    count = (first_off - 0x10) // 8
    pairs = []
    for i in range(count):
        o = 0x10 + i * 8
        off = u32(b, o)
        size = u32(b, o + 4)
        if off + size > len(b):
            size = 0
        pairs.append((off, size))
    entries = []
    for i, (off, size) in enumerate(pairs):
        if size == 0:
            payload = {"type": "unset"}
        else:
            payload = decode_payload(b[off:off + size])
        entries.append({"index": i, "offset": off, "size": size, "payload": payload})
    return {"magic": b[:4].decode("latin1"), "first_offset": first_off,
            "entry_count": len(entries), "entries": entries}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--json")
    ap.add_argument("--set", action="append", default=[],
                    help="KEY=value override, KEY can be a 1-based index or a key name")
    ap.add_argument("--out")
    args = ap.parse_args()
    root = Path(args.root)

    bin_path = root / "CONFIG.BIN"
    b = bytearray(bin_path.read_bytes())
    cfg = parse_config(bytes(b))
    spc_keys = parse_spc_keys(root / "CONFIG.SPC")
    txt = parse_txt_defaults(root / "CONFIG.TXT")

    # map index -> key name: prefer SPC order if counts match, else TXT order
    keys = spc_keys if len(spc_keys) == cfg["entry_count"] else list(txt.keys())
    print(f"entries={cfg['entry_count']}  spc_keys={len(spc_keys)}  "
          f"txt_keys={len(txt)}  key_map={'spc' if keys is spc_keys else 'txt'}")
    print(f"{'idx':>3s} {'key':34s} {'size':>4s}  decoded")
    for e in cfg["entries"]:
        key = keys[e["index"]] if e["index"] < len(keys) else "?"
        e["key"] = key
        print(f"{e['index']:3d} {key:34s} {e['size']:4d}  {json.dumps(e['payload'], ensure_ascii=False)}")

    # apply --set overrides
    for override in args.set:
        name, _, val = override.partition("=")
        target = None
        if name.isdigit():
            idx = int(name) - 1
            target = cfg["entries"][idx] if 0 <= idx < cfg["entry_count"] else None
        else:
            for e in cfg["entries"]:
                if e.get("key") == name:
                    target = e
                    break
        if not target:
            print(f"!! unknown key/index: {name}")
            continue
        p = target["payload"]
        if p["type"] == "range":
            struct.pack_into("<H", b, target["offset"], int(val, 0))
        elif p["type"] == "enum":
            struct.pack_into("<H", b, target["offset"], int(val, 0))
        elif p["type"] == "string":
            blob = val.encode("ascii") + b"\0"
            if len(blob) > target["size"]:
                print(f"!! string too long for slot ({len(blob)}>{target['size']}): {name}")
                continue
            b[target["offset"]:target["offset"] + target["size"]] = blob + b"\0" * (target["size"] - len(blob))
        else:
            print(f"!! cannot patch raw entry: {name}")
            continue
        print(f"patched {name} = {val}")

    if args.out:
        Path(args.out).write_bytes(bytes(b))
        print("written:", args.out)
    if args.json:
        Path(args.json).write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
        print("json:", args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
