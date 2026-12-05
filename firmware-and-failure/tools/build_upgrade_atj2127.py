#!/usr/bin/env python3
"""build_upgrade_atj2127.py — 生成 ATJ2127 格式的 UPGRADE.HEX（本地可验证）

依据 nfd/atj2127decrypt 参考实现还原的格式：
  file[0x000:0x200)  sector0（沿用已验证通过 init 的旧包 sector0，仅改 fw_size）
  file[0x200:0x400)  dir 密文片段 1（512B）       = enc(dir)[0:512]
  file[0x400:0x800)  blockA（沿用旧包，密钥派生用）
  file[0x800:0x1800) dir 密文片段 2（4096B）      = enc(dir)[512:4608]
  file[0x1800:0x1A00) blockB（沿用旧包）
  file[0x1A00:0x4800) dir 密文片段 3（11776B）    = enc(dir)[4608:16384]
  file[0x4800:...)   body 密文（entry 数据，base=0x800 + offset，offset>=0x4000）
  末尾 512B          FwuTail
其中 dir 明文 = 32B AFI 头 + AFI_DIR_t 条目 + 0 终止；enc = ATJ2127 流密码（atjenc32.exe 求逆矩阵）
"""
import struct
import subprocess
import sys
import hashlib
from pathlib import Path

FW = Path(r"F:\AAAAAGPTwork\results\mp3-firmware")
sys.path.insert(0, str(FW))
import fwu_build as B  # sum32, afi_entry

KEY = "1d6072a11966e04ebe14da57613ee66c901a1a960ee1dae05c0c1246b9f98776"
ATJENC = FW / "analysis" / "atjenc32.exe"
OLD = FW / "analysis" / "UPGRADE_afi_real_tail.bin"
CLIPSPORT_DIR = FW / "analysis" / "dbg-dir-decrypted.bin"   # clipsport 解密出的 16KB 目录（用于头模板）
LFI = FW / "atj2157-build" / "nand-dump" / "lfi_repaired.bin"
FLASH_ID = FW / "clipsport-1.43-unpacked" / "flash_id.bin"
OUT = FW / "analysis" / "UPGRADE_atj2127.bin"
TMP = FW / "analysis" / "atj2127-tmp"


ATJ_KEY = [0x42146EA2, 0x892C8E85, 0x9F9F6D27, 0x545FEDC3, 0x09E5C0CA, 0x2DFA7E61, 0x4E5322E6, 0xB19185B9]

def _dec512(sec: bytes, sk_words: list[int]) -> bytes:
    """与设备 fw_decrypt_atj2127 完全一致的解密（16 个 32B 块 / 512B 扇区）"""
    b = list(struct.unpack_from("<128I", sec, 0))
    key = [ATJ_KEY[i] ^ sk_words[i] for i in range(8)]
    for r in range(16):
        idx = r * 8
        roll = b[idx + 7] ^ sk_words[7]
        b[idx + 0] ^= key[1]; b[idx + 1] ^= key[2]; b[idx + 2] ^= key[3]; b[idx + 3] ^= key[4]
        b[idx + 4] ^= key[5]; b[idx + 5] ^= key[6]; b[idx + 6] ^= key[7]
        b[idx + 7] ^= (key[1] ^ key[4]) & 0xFFFFFFFF
        key[1:] = key[2:] + [roll]
    return struct.pack("<128I", *b)

SK_WORDS = list(struct.unpack("<8I", bytes.fromhex("1d6072a11966e04ebe14da57613ee66c901a1a960ee1dae05c0c1246b9f98776")))

SECTOR0 = 0x200
DIR1_OFF = 0x200            # 512 B
BLOCKA_OFF = 0x400          # 1024 B
DIR2_OFF = 0x800            # 4096 B
BLOCKB_OFF = 0x1800         # 512 B
DIR3_OFF = 0x1A00           # 11776 B
HEADER_LEN = 0x4800
BODY_BASE = 0x800
ORIGIN = 0x4000             # 第一个 entry 的 offset（保证 body 不碰 header）
FLASH_OFF = ORIGIN
LFI_OFF = ORIGIN + ((len(FLASH_ID.read_bytes()) + 511) & ~511)


def enc_file(key_hex: str, src: Path, dst: Path):
    """调用 atjenc32.exe 做 ATJ2127 加密"""
    r = subprocess.run([str(ATJENC), "enc", key_hex, str(src), str(dst)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"atjenc failed: {r.returncode}\n{r.stderr}\n{r.stdout}")
    return dst.read_bytes()


def build_directory(payload_size: int, entries: list[bytes]) -> bytes:
    tpl = bytearray(CLIPSPORT_DIR.read_bytes()[:32])
    assert tpl[:4] == b"AFI\x00"
    struct.pack_into("<I", tpl, 16, payload_size)
    d = bytearray(16384)
    d[0:32] = tpl
    off = 32
    for e in entries:
        assert len(e) == 32
        d[off:off + 32] = e
        off += 32
    # 终止项（32 字节零）之后保持全零
    return bytes(d)


def main():
    TMP.mkdir(parents=True, exist_ok=True)
    old = OLD.read_bytes()
    lfi = LFI.read_bytes()
    flash = FLASH_ID.read_bytes()

    # 1) 计算总长度
    body_end = LFI_OFF + len(lfi)          # body 明文长度（从 offset 0 起算）
    content_len = HEADER_LEN + body_end    # fw_size = 总长 - 512
    total = content_len + 512
    payload_size = total - 0xA00
    print(f"lfi={len(lfi)} flash_id={len(flash)}")
    print(f"flash_off=0x{FLASH_OFF:x} lfi_off=0x{LFI_OFF:x} body_end=0x{body_end:x}")
    print(f"content_len={content_len} total={total} payload_size={payload_size}")

    # 2) 目录明文 + 条目
    e_flash = B.afi_entry("FLASH_IDBIN", b"`", 0, FLASH_OFF, len(flash), 0, flash)
    e_lfi = B.afi_entry("FWIMAGE FW ", b"I", 0, LFI_OFF, len(lfi), 0, lfi)
    directory = build_directory(payload_size, [e_flash, e_lfi])
    (TMP / "dir-plain.bin").write_bytes(directory)

    # 3) 加密目录 / body
    dir_ct = enc_file(KEY, TMP / "dir-plain.bin", TMP / "dir-ct.bin")
    body = bytearray(body_end)
    # 文件里 0x1800..0x1A00 是 blockB（密钥派生用），必须保持不变；
    # 而 body 密文覆盖 file[0x800:]，因此 body 明文在该区间要填 解密(blockB)
    body[0x1000:0x1200] = _dec512(old[0x1800:0x1A00], SK_WORDS)
    body[FLASH_OFF:FLASH_OFF + len(flash)] = flash
    body[LFI_OFF:LFI_OFF + len(lfi)] = lfi
    (TMP / "body-plain.bin").write_bytes(bytes(body))
    body_ct = enc_file(KEY, TMP / "body-plain.bin", TMP / "body-ct.bin")

    # 4) 组装
    content = bytearray(content_len)
    content[0:SECTOR0] = old[0:SECTOR0]
    struct.pack_into("<I", content, 16, content_len)
    content[DIR1_OFF:DIR1_OFF + 512] = dir_ct[0:512]
    content[BLOCKA_OFF:BLOCKA_OFF + 1024] = old[BLOCKA_OFF:BLOCKA_OFF + 1024]
    # body 密文从 file 0x800 起，覆盖 dir2/blockB/dir3 所在区域（这些位置由 body 密文兼任）
    content[BODY_BASE:BODY_BASE + len(body_ct)] = body_ct
    assert len(dir_ct) == 16384 and len(body_ct) == body_end
    # 验证 blockB 区间未被破坏
    assert content[BLOCKB_OFF:BLOCKB_OFF + 512] == old[BLOCKB_OFF:BLOCKB_OFF + 512], "blockB mismatch"

    # 5) FwuTail
    tail = bytearray(512)
    tail[0] = 1
    tail[1] = 7
    struct.pack_into("<I", tail, 16, B.sum32(bytes(content)))
    struct.pack_into("<I", tail, 20, B.TAIL_FLAGS)
    tail[24:32] = b"FwuTail\x00"
    struct.pack_into("<I", tail, 508, B.sum32(bytes(tail[:508])))
    out = bytes(content) + bytes(tail)
    OUT.write_bytes(out)
    print(f"wrote {OUT} size={len(out)}")
    print("sha256:", hashlib.sha256(out).hexdigest())
    print("fw_size@16:", struct.unpack_from("<I", out, 16)[0], "== len-512:", len(out) - 512)
    print("sc1:", out[494] & 0xf, "sc2:", out[510] & 0xf)


if __name__ == "__main__":
    main()
