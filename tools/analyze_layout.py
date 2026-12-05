"""Layout accounting for every yqhx module + kernel service-table mapping.

Part 1: for each module, parse the header, compute how many bytes the header
        accounts for (code/data/extra) and how many are unaccounted ("appended
        region"). This quantifies the overlay-bank area per module.
Part 2: scan each module for (file offset, 0x10xxxx/0x11xxxx address) pairs,
        a candidate signature for a bank/section table.
Part 3: map KER_DATA.BIN entries (kernel service pointers) onto KER_TEXT.BIN
        function starts (from analyze_module output) and print a service map.

Usage:
  python analyze_layout.py <unpacked_dir> [--json out.json]
"""
from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def parse(blob: bytes):
    if len(blob) < 0x40 or u32(blob, 4) != 0x78687179:
        return None
    return {
        "type": chr(blob[0]) if 0x41 <= blob[0] <= 0x5A else f"0x{blob[0]:02x}",
        "group": blob[1],
        "version": f"{blob[2]}.{blob[3]}",
        "code_off": u32(blob, 8), "code_size": u32(blob, 0xC), "code_base": u32(blob, 0x10),
        "data_off": u32(blob, 0x14), "data_size": u32(blob, 0x18), "data_base": u32(blob, 0x1C),
        "bss_size": u32(blob, 0x20), "bss_base": u32(blob, 0x24),
        "init": u32(blob, 0x28), "exit": u32(blob, 0x2C),
        "extra_off": u32(blob, 0x30), "extra_size": u32(blob, 0x34),
        "export": u32(blob, 0x3C),
    }


def accounted_end(h) -> int:
    end = 0
    if h["code_off"] and h["code_size"]:
        end = max(end, h["code_off"] + h["code_size"])
    if h["data_off"] and h["data_size"]:
        end = max(end, h["data_off"] + h["data_size"])
    if h["extra_off"] and h["extra_size"]:
        end = max(end, h["extra_off"] + h["extra_size"])
    return end


def part1(root: Path):
    rows = []
    for p in sorted(root.iterdir()):
        if not p.is_file():
            continue
        blob = p.read_bytes()
        h = parse(blob)
        if not h:
            continue
        end = accounted_end(h)
        unaccounted = len(blob) - end
        rows.append({
            "file": p.name, "bytes": len(blob), **h,
            "accounted_end": end, "unaccounted_bytes": unaccounted,
            "unaccounted_pct": round(unaccounted * 100.0 / len(blob), 1) if blob else 0,
        })
    print(f"{'file':16s} {'bytes':>7s} {'code':>7s} {'data':>6s} {'extra':>6s} "
          f"{'bss':>6s} {'acct_end':>8s} {'unacct':>7s} {'%':>5s}")
    for r in rows:
        print(f"{r['file']:16s} {r['bytes']:7d} {r['code_size']:7d} {r['data_size']:6d} "
              f"{r['extra_size']:6d} {r['bss_size']:6d} {r['accounted_end']:8d} "
              f"{r['unaccounted_bytes']:7d} {r['unaccounted_pct']:5.1f}")
    return rows


def part2(root: Path, rows):
    print("\n=== (file_offset, 0x10xxxx/0x11xxxx) candidate bank-table pairs ===")
    out = {}
    for r in rows:
        blob = (root / r["file"]).read_bytes()
        n = len(blob)
        pairs = []
        for o in range(0, n - 8, 2):
            a = u32(blob, o)
            b = u32(blob, o + 4)
            if 0x1000 <= a < n and 0x100000 <= b < 0x120000:
                pairs.append((o, a, b))
        if pairs:
            out[r["file"]] = pairs
            shown = ", ".join(f"@0x{o:x}:off=0x{a:x}->0x{b:08x}" for o, a, b in pairs[:6])
            print(f"  {r['file']:16s} n={len(pairs):3d}  {shown}")
    return out


def part3(root: Path):
    print("\n=== kernel service table (KER_DATA.BIN) -> KER_TEXT functions ===")
    data_p = root / "KER_DATA.BIN"
    text_p = root / "KER_TEXT.BIN"
    if not data_p.exists() or not text_p.exists():
        print("  KER_DATA.BIN / KER_TEXT.BIN not found")
        return {}
    data = data_p.read_bytes()
    text = text_p.read_bytes()
    base = 0x119F80
    # function starts from the analyze_module JSON if available
    fn_starts = []
    json_p = Path(__file__).resolve().parent / "analysis" / "KER_TEXT.disasm.json"
    if json_p.exists():
        meta = json.loads(json_p.read_text(encoding="utf-8"))
        fn_starts = [int(x, 16) if isinstance(x, str) else x for x in meta.get("functions", [])]
    services = []
    for i in range(0, len(data) - 4, 4):
        v = u32(data, i)
        if base <= v < base + len(text):
            off = v - base
            # nearest function start <= v
            f = max([s for s in fn_starts if s <= v], default=None)
            services.append({"index": i // 4, "addr": v, "offset": off,
                             "function": f"0x{f:08x}" if f else None,
                             "function_off": (f - base) if f else None,
                             "bytes": text[off:off + 8].hex()})
    print(f"  entries pointing into KER_TEXT: {len(services)} / {len(data)//4}")
    for s in services[:40]:
        print(f"    [{s['index']:3d}] 0x{s['addr']:08x} (KER_TEXT+0x{s['offset']:x}) "
              f"func={s['function']} bytes={s['bytes']}")
    return services


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--json")
    args = ap.parse_args()
    root = Path(args.root)
    rows = part1(root)
    pairs = part2(root, rows)
    services = part3(root)
    if args.json:
        Path(args.json).write_text(json.dumps({
            "modules": rows, "bank_pairs": pairs, "kernel_services": services,
        }, indent=2), encoding="utf-8")
        print("\nwritten:", args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
