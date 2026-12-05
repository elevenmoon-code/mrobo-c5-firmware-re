"""Full annotated disassembly of a yqhx module to a text file.

Improves on disasm_module.py by:
  * disassembling the whole code section,
  * recovering function boundaries from ``bl``/``b`` targets and literal-pool
    function pointers,
  * resolving every PC-relative literal and labelling it as code/data/unknown,
  * following literals that point into the module's data section and dumping the
    bytes they reference (useful for spotting descriptor tables),
  * writing an annotated listing plus a JSON call graph.

Usage: python analyze_module.py <module> [--out out.txt] [--json out.json]
"""
from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path

import capstone


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def parse_yqhx(b: bytes) -> dict | None:
    if len(b) < 0x40 or u32(b, 4) != 0x78687179:
        return None
    return {
        "type": chr(b[0]) if 0x41 <= b[0] <= 0x5A else f"0x{b[0]:02x}",
        "group": b[1],
        "version": f"{b[2]}.{b[3]}",
        "code_off": u32(b, 8), "code_size": u32(b, 0xC), "code_base": u32(b, 0x10),
        "data_off": u32(b, 0x14), "data_size": u32(b, 0x18), "data_base": u32(b, 0x1C),
        "bss_size": u32(b, 0x20), "bss_base": u32(b, 0x24),
        "init": u32(b, 0x28), "exit": u32(b, 0x2C),
        "extra_off": u32(b, 0x30), "extra_size": u32(b, 0x34),
        "export": u32(b, 0x3C),
    }


def hexdump(blob: bytes, start: int, n: int, base: int | None = None) -> list[str]:
    lines = []
    for i in range(0, n, 16):
        o = start + i
        chunk = blob[o:o + 16]
        addr = f"0x{base + i:08x}" if base is not None else f"0x{o:08x}"
        text = "".join(chr(x) if 32 <= x < 127 else "." for x in chunk)
        words = " ".join(f"{x:02x}" for x in chunk)
        lines.append(f"{addr}: {words:<48s} |{text}|")
    return lines


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("module")
    ap.add_argument("--out")
    ap.add_argument("--json")
    ap.add_argument("--raw", action="store_true", help="treat the file as raw code (no yqhx header)")
    ap.add_argument("--base", type=lambda s: int(s, 0), default=0x119F80,
                    help="load base for --raw mode")
    args = ap.parse_args()

    path = Path(args.module)
    blob = path.read_bytes()
    if args.raw:
        info = {
            "type": "raw", "group": 0, "version": "raw",
            "code_off": 0, "code_size": len(blob), "code_base": args.base,
            "data_off": 0, "data_size": 0, "data_base": 0,
            "bss_size": 0, "bss_base": 0,
            "init": args.base, "exit": 0,
            "extra_off": 0, "extra_size": 0, "export": 0,
        }
    else:
        info = parse_yqhx(blob)
        if not info:
            raise SystemExit("not a yqhx module")

    code_off, code_size, code_base = info["code_off"], info["code_size"], info["code_base"]
    code = blob[code_off:code_off + code_size]
    code_end = code_base + code_size

    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    md.detail = False

    # Capstone stops at the first invalid halfword. Firmware code sections are
    # interleaved with literal pools and data, so disassemble in a loop and skip
    # 2 bytes whenever the decoder stalls.
    insns = []
    off = 0
    while off < len(code):
        progress = False
        for insn in md.disasm(code[off:], code_base + off):
            insns.append(insn)
            off += insn.size
            progress = True
        if progress and off < len(code):
            off += 2
    by_addr = {i.address: i for i in insns}

    # function starts: init + call targets + odd literals in [code_base, code_end)
    starts = {info["init"] & ~1} if info["init"] else set()
    calls = {}
    for i in insns:
        if i.mnemonic in ("bl", "blx"):
            t = i.op_str.strip().lstrip("#")
            try:
                tgt = int(t, 16)
            except ValueError:
                continue
            calls[tgt] = calls.get(tgt, 0) + 1
            starts.add(tgt & ~1)
    for i in insns:
        if i.mnemonic == "ldr" and "[pc" in i.op_str:
            try:
                imm = int(i.op_str.split("#")[-1].rstrip("]"), 0)
            except ValueError:
                continue
            lit_addr = ((i.address + 4) & ~3) + imm
            lit_off = code_off + (lit_addr - code_base)
            if 0 <= lit_off <= len(blob) - 4:
                v = u32(blob, lit_off)
                if code_base <= v < code_end:
                    starts.add(v & ~1)

    starts = sorted(s for s in starts if code_base <= s < code_end)

    lines = []
    lines.append(f"# {path.name}")
    lines.append(f"# yqhx type={info['type']} group={info['group']} ver={info['version']}")
    lines.append(f"# code 0x{code_size:x}@0x{code_base:08x}  data 0x{info['data_size']:x}@0x{info['data_base']:08x} "
                 f"bss 0x{info['bss_size']:x}@0x{info['bss_base']:08x} extra 0x{info['extra_size']:x}")
    lines.append(f"# functions detected: {len(starts)}")
    lines.append("")

    # data section hexdump for reference
    if info["data_size"]:
        lines.append("## data section")
        lines.extend(hexdump(blob, info["data_off"], info["data_size"], info["data_base"]))
        lines.append("")

    lit_report = []
    for fi, start in enumerate(starts):
        end = starts[fi + 1] if fi + 1 < len(starts) else code_end
        lines.append(f"## func_{fi} 0x{start:08x}-0x{end:08x}")
        for i in insns:
            if not (start <= i.address < end):
                continue
            note = ""
            if i.mnemonic == "ldr" and "[pc" in i.op_str:
                try:
                    imm = int(i.op_str.split("#")[-1].rstrip("]"), 0)
                except ValueError:
                    imm = 0
                lit_addr = ((i.address + 4) & ~3) + imm
                lit_off = code_off + (lit_addr - code_base)
                if 0 <= lit_off <= len(blob) - 4:
                    v = u32(blob, lit_off)
                    if code_base <= v < code_end:
                        note = f"  ; =0x{v:08x} (code+0x{v - code_base:x})"
                    elif info["data_off"] and info["data_base"] <= v < info["data_base"] + max(info["data_size"], 0x1000):
                        fo = info["data_off"] + (v - info["data_base"])
                        raw = blob[fo:fo + 16]
                        note = f"  ; =0x{v:08x} (data+0x{v - info['data_base']:x}) {raw.hex()}"
                    else:
                        note = f"  ; =0x{v:08x}"
                    lit_report.append({"insn": f"0x{i.address:08x}", "value": f"0x{v:08x}"})
            lines.append(f"  0x{i.address:08x}: {i.mnemonic:8s} {i.op_str}{note}")
        lines.append("")

    text = "\n".join(lines)
    out = Path(args.out) if args.out else path.with_suffix(path.suffix + ".disasm.txt")
    out.write_text(text, encoding="utf-8")
    print(f"{path.name}: {len(insns)} insns, {len(starts)} funcs -> {out}")
    if args.json:
        Path(args.json).write_text(json.dumps({
            "module": str(path), "header": info,
            "instructions": len(insns), "functions": starts,
            "calls": {f"0x{k:08x}": v for k, v in sorted(calls.items())},
            "literals": lit_report,
        }, indent=2), encoding="utf-8")
        print("json:", args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
