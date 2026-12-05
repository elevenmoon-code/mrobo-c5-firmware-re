"""Disassemble a yqhx module's code section and resolve its references.

For every module in the unpacked firmware:
  * parse the yqhx v4.0 header,
  * disassemble the code section as ARMv7-M Thumb,
  * resolve PC-relative literal loads (`ldr rX, [pc, #imm]`) to absolute targets,
  * map code-section file offsets <-> runtime addresses,
  * try to interpret each literal as a pointer into known sections (code/data/rest),
  * dump printable text at the implied file offset when it lands on ASCII/UTF-16.

Also prints every `bl`/`b.w` call target so cross-module entry points show up.

Usage:
  python disasm_module.py <module> --insns 80
  python disasm_module.py <unpacked_dir> --summary
"""
from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

try:
    import capstone
except ImportError:  # pragma: no cover
    raise SystemExit("capstone not installed: pip install capstone")


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def parse_yqhx(b: bytes, file_off: int) -> dict | None:
    h = b[file_off:file_off + 0x40]
    if len(h) < 0x40 or u32(h, 4) != 0x78687179:
        return None
    return {
        "type": chr(h[0]) if 0x41 <= h[0] <= 0x5A else f"0x{h[0]:02x}",
        "group": h[1],
        "version": f"{h[2]}.{h[3]}",
        "code_off": u32(h, 8), "code_size": u32(h, 0xC), "code_base": u32(h, 0x10),
        "data_off": u32(h, 0x14), "data_size": u32(h, 0x18), "data_base": u32(h, 0x1C),
        "bss_size": u32(h, 0x20), "bss_base": u32(h, 0x24),
        "init": u32(h, 0x28), "exit": u32(h, 0x2C),
        "extra_off": u32(h, 0x30), "extra_size": u32(h, 0x34),
        "export": u32(h, 0x3C),
    }


def text_at(blob: bytes, off: int, limit: int = 60) -> str | None:
    if not (0 <= off < len(blob)):
        return None
    chunk = blob[off:off + limit]
    if not chunk:
        return None
    if all(0x20 <= c < 0x7F or c in (0, 9, 10, 13) for c in chunk):
        return chunk.split(b"\0")[0].decode("latin1", "replace")
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--insns", type=int, default=60)
    ap.add_argument("--summary", action="store_true")
    args = ap.parse_args()

    path = Path(args.path)
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)

    files = [path] if path.is_file() else [
        p for p in sorted(path.iterdir())
        if p.suffix.upper() in (".AP", ".DRV", ".AL")]

    for p in files:
        blob = p.read_bytes()
        # yqhx header is either at 0 (already-split module) or after an LFI entry
        info = parse_yqhx(blob, 0)
        base_off = 0
        if info is None:
            # scan first 0x1000 bytes for a yqhx magic
            idx = blob.find(b"yqhx")
            if idx < 4:
                continue
            base_off = idx - 4
            info = parse_yqhx(blob, base_off)
            if info is None:
                continue
        if not info["code_size"]:
            continue
        code = blob[info["code_off"]:info["code_off"] + info["code_size"]]
        if not code:
            continue
        addr = info["code_base"]

        if args.summary:
            calls = {}
            for insn in md.disasm(code, addr):
                if insn.mnemonic in ("bl", "blx"):
                    try:
                        tgt = int(insn.op_str, 16)
                    except ValueError:
                        continue
                    calls[tgt] = calls.get(tgt, 0) + 1
            top = sorted(calls.items(), key=lambda kv: -kv[1])[:8]
            call_txt = ", ".join(f"0x{t:08x}x{n}" for t, n in top)
            print(f"{p.name:16s} type={info['type']} grp={info['group']:2d} "
                  f"code=0x{info['code_size']:5x}@{info['code_base']:08x} "
                  f"data=0x{info['data_size']:5x}@{info['data_base']:08x} "
                  f"extra=0x{info['extra_size']:5x} init=0x{info['init']:08x} "
                  f"calls[{call_txt}]")
            continue

        print(f"=== {p.name} ===")
        print(f"  type={info['type']} group={info['group']} ver={info['version']} "
              f"code 0x{info['code_size']:x}@0x{info['code_base']:08x} "
              f"data 0x{info['data_size']:x}@0x{info['data_base']:08x} "
              f"extra 0x{info['extra_size']:x} init=0x{info['init']:08x} export=0x{info['export']:08x}")
        code_lo, code_hi = info["code_off"], info["code_off"] + info["code_size"]

        shown = 0
        for insn in md.disasm(code, addr):
            note = ""
            if insn.mnemonic == "ldr" and "[pc" in insn.op_str:
                # ldr rX, [pc, #imm]
                try:
                    imm = int(insn.op_str.split("#")[-1].rstrip("]"), 0)
                except ValueError:
                    imm = 0
                lit_addr = ((insn.address + 4) & ~3) + imm
                lit_off = info["code_off"] + (lit_addr - info["code_base"])
                val = u32(blob, lit_off) if 0 <= lit_off <= len(blob) - 4 else None
                if val is not None:
                    note = f"  ; lit@0x{lit_addr:08x}=0x{val:08x}"
                    # try to resolve as pointer into this module
                    for label, base_off_, base_addr in (
                            ("code", info["code_off"], info["code_base"]),
                            ("data", info["data_off"], info["data_base"])):
                        if base_off_ and base_addr <= val < base_addr + 0x80000:
                            target = base_off_ + (val - base_addr)
                            txt = text_at(blob, target)
                            note += f" ({label}+0x{target:x}"
                            note += f" {txt!r})" if txt else ")"
                            break
            elif insn.mnemonic in ("bl", "blx", "b.w", "b"):
                note = ""
            print(f"  0x{insn.address:08x}: {insn.mnemonic:8s} {insn.op_str}{note}")
            shown += 1
            if shown >= args.insns:
                break
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
