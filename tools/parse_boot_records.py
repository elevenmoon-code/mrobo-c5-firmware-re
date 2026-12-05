"""Offline parser for the ATJ2157 boot records dumped from NAND.

Inputs (default):
  atj2157-build/nand-dump/mbrec0.bin   -- 0x400-byte MBREC, copy 0
  atj2157-build/nand-dump/brec0.bin    -- BREC copy 0 (tag/config page + section list)

Field layout comes from actions_flash payload_arm/nandread.c and
actions_dump_winusb.c (nandread_init/dump_brec/find_lfi).

Outputs JSON to stdout and atj2157-build/nand-dump/boot-record-parse.json.
"""
from pathlib import Path
import hashlib
import json
import struct

BASE = Path(__file__).resolve().parent
DUMP = BASE / "atj2157-build" / "nand-dump"


def u16(buf, off):
    return struct.unpack_from("<H", buf, off)[0]


def u32(buf, off):
    return struct.unpack_from("<I", buf, off)[0]


def adfu_checksum(buf, n):
    """Port of adfu_checksum(): xor of first u16 with (sum of remaining u16 + 0x1234)."""
    words = struct.unpack_from("<" + "H" * (n // 2), buf, 0)
    total = sum(words[1:]) & 0xFFFF
    return words[0] ^ ((total + 0x1234) & 0xFFFF)


def parse_mbrec(b):
    m = {
        "file_bytes": len(b),
        "sha256": hashlib.sha256(b).hexdigest(),
        "marker_at_0x02": f"0x{b[2]:02x}",
        "head_64_hex": b[:64].hex(),
    }
    if b[2] != 0x5A:
        m["error"] = "unexpected marker (expected 0x5a)"
        return m
    m.update({
        "brec_rowaddr_units": {"copy0": b[3], "copy1": b[4]},
        "psec": b[5],
        "b1": b[6],
        "b2": b[7],
        "rsize": b[8],
        "b4": b[9],
        "b5": b[10],
        "cmd_fe": b[11],
        "pages_per_block": u16(b, 12),
        "page_bytes": u16(b, 14),
        "h8_rowaddr_row_unit": u16(b, 12),
    })
    ppb = m["pages_per_block"]
    psz = m["page_bytes"]
    m["block_bytes"] = ppb * psz
    h8 = m["h8_rowaddr_row_unit"] or 0x100
    m["brec_rowaddr"] = {k: v * h8 for k, v in m["brec_rowaddr_units"].items()}
    return m


def parse_brec(b, psize):
    r = {
        "file_bytes": len(b),
        "sha256": hashlib.sha256(b).hexdigest(),
    }
    brec_sec = u16(b, 0x04)
    brec2_sec = u16(b, 0x06)
    fw_sectors = u32(b, 0x08)
    r.update({
        "brec_sectors": brec_sec,
        "brec2_sectors": brec2_sec,
        "brec_bytes_by_header": brec_sec * 512,
        "brec2_bytes_by_header": brec2_sec * 512,
        "firmware_sectors": fw_sectors,
        "firmware_bytes": fw_sectors * 512,
        "firmware_sectors_hex": hex(fw_sectors),
        "nblock": u16(b, 0x8E),
        "checksum_stored": f"0x{u16(b, 0):04x}",
    })
    check_len = min(brec_sec * 512, len(b), 0x10000)
    r["checksum_calc"] = f"0x{adfu_checksum(b, check_len):04x}"
    r["checksum_ok"] = adfu_checksum(b, check_len) == 0
    r["tags_present"] = b[0x3C0] if len(b) > 0x3C0 else None
    if is_ff_region(b, 0x3C0, 0x400):
        r["config_area"] = "0xFF (no per-block remap table)"
    return r


def is_ff_region(buf, start, end):
    if len(buf) < end:
        return False
    return all(x == 0xFF for x in buf[start:end])


def main():
    result = {}
    mbrec_path = DUMP / "mbrec0.bin"
    brec_path = DUMP / "brec0.bin"
    if not mbrec_path.exists():
        raise SystemExit(f"missing {mbrec_path}")
    mbrec = parse_mbrec(mbrec_path.read_bytes())
    result["mbrec0"] = mbrec
    if brec_path.exists():
        psize = mbrec.get("page_bytes") or 0x2000
        result["brec0"] = parse_brec(brec_path.read_bytes(), psize)
    for other in ("mbrec1.bin", "brec1.bin"):
        p = DUMP / other
        if p.exists():
            result[other] = {"bytes": p.stat().st_size,
                             "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
    text = json.dumps(result, indent=2, ensure_ascii=False)
    (DUMP / "boot-record-parse.json").write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
