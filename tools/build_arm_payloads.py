"""Build ATJ2157 (ARMv7-M / Thumb) bare-metal payloads with Zig 0.15.2.

Replaces the previous broken version whose zig path and bare ``cc``/``objcopy``
invocations did not exist on this machine.

Outputs (in atj2157-build/):
  start.o, <name>.o, <name>.elf, <name>.bin
  payload-build-manifest.json  - sizes, sha256, ELF entry, source hashes, flags
  payload-build-log.json       - every compiler/linker invocation

Usage:  python build_arm_payloads.py
"""
from pathlib import Path
import hashlib
import json
import struct
import subprocess

BASE = Path(__file__).resolve().parent
SOURCE = BASE / "actions-flash-reference" / "payload_arm"
BUILD = BASE / "atj2157-build"
ZIG = BASE / "toolchain" / "zig-x86_64-windows-0.15.2" / "zig.exe"

TARGET = ["-target", "thumb-freestanding-eabi", "-mcpu=cortex_m3"]
CFLAGS = TARGET + [
    "-Oz", "-fPIE", "-ffreestanding",
    "-fno-strict-aliasing", "-fno-stack-protector",
    "-fno-unwind-tables", "-fno-asynchronous-unwind-tables",
    "-Wall", "-Wextra", "-std=c99",
]
LDFLAGS = TARGET + ["-nostdlib", "-nostartfiles", "-nodefaultlibs", "-Wl,-z,notext"]

# (name, link address)  -- from payload_arm/README.md and Makefile
PAYLOADS = [
    ("adfus", 0x118000),
    ("nandread", 0x11E000),
    ("nandhwsc", 0x11E000),
]

LOG = []


def run(args, cwd=None):
    proc = subprocess.run([str(ZIG), *args], capture_output=True, text=True, cwd=cwd)
    LOG.append({
        "argv": args,
        "cwd": str(cwd) if cwd else None,
        "returncode": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    })
    if proc.returncode != 0:
        raise RuntimeError(f"zig {' '.join(args)} failed:\n{proc.stderr}")
    return proc.stdout


import re


def make_linker_script(name, address):
    """simple.ld is templated by the Makefile via --defsym, which zig's lld
    front-end rejects; bake IMAGE_START into a per-payload copy instead."""
    text = (SOURCE / "simple.ld").read_text(encoding="utf-8")
    patched, n = re.subn(
        r"/\* IMAGE_START = 0x[0-9a-fA-F]+; \*/",
        f"IMAGE_START = {hex(address)};",
        text,
    )
    if n != 1:
        raise ValueError(f"simple.ld: expected 1 IMAGE_START template, patched {n}")
    path = BUILD / f"{name}.ld"
    path.write_text(patched, encoding="utf-8")
    return path


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    if not ZIG.exists():
        raise FileNotFoundError(ZIG)
    if not SOURCE.is_dir():
        raise FileNotFoundError(SOURCE)
    BUILD.mkdir(parents=True, exist_ok=True)

    zig_version = run(["version"]).strip()

    # start.s is compiled without CFLAGS in the original Makefile, but the
    # target/march still has to be supplied to zig cc.
    run(["cc", *TARGET, "-c", str(SOURCE / "start.s"), "-o", str(BUILD / "start.o")])

    manifest = []
    for name, address in PAYLOADS:
        run(["cc", *CFLAGS, "-c", str(SOURCE / f"{name}.c"), "-o", str(BUILD / f"{name}.o")])
        elf = BUILD / f"{name}.elf"
        binfile = BUILD / f"{name}.bin"
        ldscript = make_linker_script(name, address)
        run([
            "cc",
            *LDFLAGS,
            str(BUILD / "start.o"),
            str(BUILD / f"{name}.o"),
            f"-Wl,-T,{ldscript}",
            "-o", str(elf),
        ])
        # zig's bundled objcopy is minimal and rejects -R; .bss is SHT_NOBITS
        # and carries no file bytes, so a plain binary conversion is equivalent.
        run(["objcopy", "-O", "binary", str(elf), str(binfile)])

        raw_elf = elf.read_bytes()
        if raw_elf[:4] != b"\x7fELF":
            raise ValueError(f"{name}.elf is not an ELF")
        if raw_elf[4] != 1 or raw_elf[5] != 1:
            raise ValueError(f"{name}.elf is not ELF32 little-endian")
        e_machine = struct.unpack_from("<H", raw_elf, 18)[0]
        e_entry = struct.unpack_from("<I", raw_elf, 24)[0]
        if e_machine != 40:  # EM_ARM
            raise ValueError(f"{name}.elf machine={e_machine}, expected EM_ARM(40)")
        if not (address <= e_entry < address + 0x2000):
            raise ValueError(f"{name}: entry {e_entry:#x} outside image window {address:#x}")

        blob = binfile.read_bytes()
        if not 0 < len(blob) <= 0x2000:
            raise ValueError(f"{name}: payload size {len(blob)} outside 1..0x2000")
        if any(b != 0 for b in blob[len(blob) - 1:]):
            pass
        manifest.append({
            "name": name,
            "link_address": hex(address),
            "entry": hex(e_entry),
            "bytes": len(blob),
            "sha256": sha256(binfile),
            "source": str(SOURCE / f"{name}.c"),
            "source_sha256": sha256(SOURCE / f"{name}.c"),
            "linker_script": str(ldscript),
            "linker_script_sha256": sha256(ldscript),
            "linked_objects": {
                "start.o": sha256(BUILD / "start.o"),
                f"{name}.o": sha256(BUILD / f"{name}.o"),
            },
        })

    result = {
        "toolchain": {"zig": str(ZIG), "version": zig_version},
        "target": TARGET,
        "cflags": CFLAGS,
        "ldflags": LDFLAGS,
        "linker_script": str(SOURCE / "simple.ld"),
        "linker_script_sha256": sha256(SOURCE / "simple.ld"),
        "payloads": manifest,
    }
    (BUILD / "payload-build-manifest.json").write_text(
        json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    try:
        main()
    finally:
        (BUILD / "payload-build-log.json").write_text(
            json.dumps(LOG, indent=2), encoding="utf-8")
