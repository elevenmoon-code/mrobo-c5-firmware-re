#!/usr/bin/env python3
"""build_upgrade_v2.py — 在 v1 基础上补 MBREC / BREC 条目，贴近厂商包结构

条目顺序（与厂商包一致的思路）：
  FLASH_IDBIN (type '`')
  MBREC   BIN (type 'M', 1024B, 来自设备 dump)
  BRECF644BIN (type 'B', sub_type 0xf644, 设备 brec0.bin)
  FWIMAGE FW  (type 'I', LFI 镜像)
"""
import struct, sys, hashlib
from pathlib import Path

FW = Path(r"F:\AAAAAGPTwork\results\mp3-firmware")
sys.path.insert(0, str(FW))
sys.path.insert(0, str(FW / "tools"))
import fwu_build as B
import build_upgrade_atj2127 as V1   # 复用 enc_file / build_directory / _dec512 / 常量

TMP = FW / "analysis" / "v2-tmp"
TMP.mkdir(parents=True, exist_ok=True)

LFI = FW / "atj2157-build" / "nand-dump" / "lfi_repaired.bin"
FLASH_ID = FW / "clipsport-1.43-unpacked" / "flash_id.bin"
MBREC = FW / "atj2157-build" / "nand-dump" / "mbrec0.bin"
BREC = FW / "atj2157-build" / "nand-dump" / "brec0.bin"
OUT = FW / "analysis" / "UPGRADE_v2_full.bin"

HEADER_LEN = 0x4800
BODY_BASE = 0x800
ORIGIN = 0x4000


def pad512(b: bytes) -> bytes:
    return b + b"\xff" * ((512 - len(b) % 512) % 512)


def main():
    lfi = LFI.read_bytes()
    flash = FLASH_ID.read_bytes()
    mbrec = MBREC.read_bytes()
    brec = pad512(BREC.read_bytes())

    off = ORIGIN
    entries = []
    def add(name, typ, data, sub=0):
        nonlocal off
        e = B.afi_entry(name, typ.encode() if isinstance(typ, str) else typ, 0, off, len(data), sub, data)
        entries.append((e, data))
        off += (len(data) + 511) & ~511
        return e

    add("FLASH_IDBIN", "`", flash)
    add("MBREC   BIN", "M", mbrec)
    add("BRECF644BIN", "B", brec, 0xF644)
    add("FWIMAGE FW ", "I", lfi)

    body_end = off
    content_len = HEADER_LEN + body_end
    total = content_len + 512
    payload_size = total - 0xA00
    print(f"entries={len(entries)} body_end=0x{body_end:x} total={total}")

    entry_bytes = [e for e, _ in entries]
    directory = V1.build_directory(payload_size, entry_bytes)
    (TMP / "dir-plain.bin").write_bytes(directory)
    dir_ct = V1.enc_file(V1.KEY, TMP / "dir-plain.bin", TMP / "dir-ct.bin")

    old = V1.OLD.read_bytes()
    body = bytearray(body_end)
    body[0x1000:0x1200] = V1._dec512(old[0x1800:0x1A00], V1.SK_WORDS)
    cur = ORIGIN
    for e, data in entries:
        body[cur:cur + len(data)] = data
        cur += (len(data) + 511) & ~511
    (TMP / "body-plain.bin").write_bytes(bytes(body))
    body_ct = V1.enc_file(V1.KEY, TMP / "body-plain.bin", TMP / "body-ct.bin")

    content = bytearray(content_len)
    content[0:0x200] = old[0:0x200]
    struct.pack_into("<I", content, 16, content_len)
    content[0x200:0x400] = dir_ct[0:512]
    content[0x400:0x800] = old[0x400:0x800]
    content[BODY_BASE:BODY_BASE + len(body_ct)] = body_ct

    tail = bytearray(512)
    tail[0] = 1; tail[1] = 7
    struct.pack_into("<I", tail, 16, B.sum32(bytes(content)))
    struct.pack_into("<I", tail, 20, B.TAIL_FLAGS)
    tail[24:32] = b"FwuTail\x00"
    struct.pack_into("<I", tail, 508, B.sum32(bytes(tail[:508])))
    out = bytes(content) + bytes(tail)
    OUT.write_bytes(out)
    print("wrote", OUT, len(out))
    print("sha256", hashlib.sha256(out).hexdigest())


if __name__ == "__main__":
    main()
