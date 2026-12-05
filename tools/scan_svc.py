"""Inventory the ARMv7-M SVC syscall ABI used by the Actions ATJ2157 firmware.

Thumb SVC encoding is 16-bit `0xDFxx` (bytes: imm8, 0xDF), so a whole-file byte
scan finds every syscall site, including ones in the appended overlay banks
whose link addresses are not yet fully mapped.

Also decodes KER_INIT.BIN's vector table (the kernel is entered through it) and
locates the SVC handler entry.

Usage:
  python scan_svc.py <unpacked_dir> [--json out.json]
"""
from __future__ import annotations

import argparse
import collections
import json
import struct
from pathlib import Path

import capstone


def scan_svc(blob: bytes):
    """Return [(file_offset, imm8)] for every 0xDFxx halfword."""
    hits = []
    for i in range(0, len(blob) - 1):
        if blob[i + 1] == 0xDF:
            hits.append((i, blob[i]))
    return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--json")
    args = ap.parse_args()
    root = Path(args.root)

    per_module = {}
    total = collections.Counter()
    for p in sorted(root.iterdir()):
        if not p.is_file():
            continue
        blob = p.read_bytes()
        hits = scan_svc(blob)
        if not hits:
            continue
        counter = collections.Counter(imm for _, imm in hits)
        per_module[p.name] = {
            "count": len(hits),
            "imm_histogram": dict(sorted(counter.items())),
            "sites": [{"offset": off, "imm": imm} for off, imm in hits[:200]],
        }
        total.update(counter)
        print(f"{p.name:16s} svc={len(hits):4d}  imms={dict(sorted(counter.items()))}")

    print("\n=== global SVC immediate histogram ===")
    for imm, n in total.most_common():
        print(f"  svc #{imm:<3d} (0x{imm:02x})  x{n}")

    # kernel vector table: KER_INIT.BIN is the interrupt vector block
    print("\n=== KER_INIT.BIN vector table ===")
    init_p = root / "KER_INIT.BIN"
    vectors = []
    if init_p.exists():
        init = init_p.read_bytes()
        md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
        base = 0x119F80  # kernel text base; KER_INIT is relocated with the kernel
        for insn in md.disasm(init[:0x60], base):
            print(f"  0x{insn.address:08x}: {insn.mnemonic:8s} {insn.op_str}")
            vectors.append({"addr": insn.address, "mnemonic": insn.mnemonic,
                            "op_str": insn.op_str})

    if args.json:
        Path(args.json).write_text(json.dumps({
            "per_module": per_module,
            "global_histogram": dict(sorted(total.items())),
            "ker_init_vectors": vectors,
        }, indent=2), encoding="utf-8")
        print("\nwritten:", args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
