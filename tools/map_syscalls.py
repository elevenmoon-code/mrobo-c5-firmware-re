"""Map the ATJ2157 SVC syscall table (KER_DATA.BIN) to handler functions.

KER_DATA.BIN is 1024 bytes = 256 entries, one per Thumb `svc #imm8` value.
Each entry is a Thumb function pointer (bit0 set) into KER_TEXT.BIN, which is
loaded at 0x119F80.

Usage:
  python map_syscalls.py <unpacked_dir> [--json out.json] [--insns 8]
"""
from __future__ import annotations

import argparse
import collections
import json
import struct
from pathlib import Path

import capstone

KER_TEXT_BASE = 0x119F80


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--json")
    ap.add_argument("--insns", type=int, default=8)
    args = ap.parse_args()
    root = Path(args.root)

    text = (root / "KER_TEXT.BIN").read_bytes()
    data = (root / "KER_DATA.BIN").read_bytes()

    usage = collections.Counter()
    svc_json = Path("analysis/svc-inventory.json")
    if svc_json.exists():
        inv = json.loads(svc_json.read_text(encoding="utf-8"))
        for m, info in inv.get("per_module", {}).items():
            if m.endswith((".AP", ".DRV", ".AL")) or m.startswith("KER"):
                for k, v in info.get("imm_histogram", {}).items():
                    usage[int(k)] += v

    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    md.detail = False
    rows = []
    for idx in range(256):
        value = struct.unpack_from("<I", data, idx * 4)[0]
        entry = {"svc": idx, "value": value, "uses": usage.get(idx, 0),
                 "kind": "other"}
        if KER_TEXT_BASE <= value < KER_TEXT_BASE + len(text):
            addr = value & ~1
            off = addr - KER_TEXT_BASE
            insns = []
            for insn in md.disasm(text[off:off + args.insns * 4 + 8], addr):
                insns.append(f"{insn.mnemonic} {insn.op_str}")
                if len(insns) >= args.insns:
                    break
            entry.update({"kind": "ker_text", "handler": addr,
                          "file_offset": off, "insns": insns})
        rows.append(entry)

    named = {
        0: "memcpy", 1: "memset", 2: "memcmp", 6: "strncpy",
        7: "utf16_strlen(wcslen)", 8: "wcscpy/wcsncpy", 9: "wcscat",
        10: "uint_to_decimal(itoa)", 70: "get_rtc_time (tentative)",
    }
    for r in rows:
        if r["svc"] in named and r["kind"] == "ker_text":
            r["name"] = named[r["svc"]]

    print(f"{'svc':>3s} {'uses':>5s} {'value':>10s} {'name':<24s} first insns")
    for r in rows:
        if r["kind"] != "ker_text":
            continue
        print(f"{r['svc']:3d} {r['uses']:5d} 0x{r['value']:08x} "
              f"{r.get('name', '-'):<24s} " + " | ".join(r["insns"]))

    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=2), encoding="utf-8")
        print("written:", args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
