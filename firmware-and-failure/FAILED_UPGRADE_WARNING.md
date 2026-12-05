# ⚠️ FAILED / BRICKING UPGRADE PACKAGE — READ THIS BEFORE FLASHING

**Do NOT flash `UPGRADE_v2_full_BRICKED.bin` on a working device.**

This is the exact upgrade package that was accepted by an mrobo C5 (Actions ATJ2157)
and reported “升级成功 / upgrade success” on screen at 90%, but **bricked the device**:
after the upgrade the player never boots again and only enumerates in BROM ADFU mode
(`USB 10d6:10d6`).

- File: `UPGRADE_v2_full_BRICKED.bin`
- Size: 24,978,432 bytes
- SHA-256: `7DC0D80A204048D90DC43C83F2C67092A0306434CAD5CA444C336299B27D37F6`
- Package layout: FLASH_IDBIN + MBREC BIN + BRECF644BIN + FWIMAGE FW (LFI 1.56)

## What went wrong (root cause)

The upgrade program wrote the **MBREC** entry (`MBREC   BIN`, 1024 bytes copied from the
device's own `mbrec0.bin`) to the wrong place/format, corrupting NAND **block 0 page 0**:

```
original block0 page0 (mbrec0.bin): 92 d6 5a 03 04 10 03 2a 04 18 00 00 00 01 00 20 ...
after upgrade block0 page0        : 63 27 c0 99 f6 e2 96 bf 13 0f 58 58 58 59 d7 f7 ...
bytes equal in first 8192: 6 / 8192
MBREC checksum: stored 0x2763, calculated 0xE72F  -> INVALID
```

Because boot ROM (BROM) validates MBREC (stage-1 bootloader) before anything else, the
device falls straight into ADFU/DFU mode (`10d6:10d6`) with a black screen. The LFI
firmware itself was written correctly (copy A page 0 read back byte-identical to the
original backup), so only the boot chain is broken.

**Conclusion: including an MBREC entry whose 1024-byte record does not match what the
vendor flasher expects (length/offset/page semantics) is enough to brick the device.
Do not add MBREC/BREC entries to a self-made package unless you have verified the exact
container semantics — or you have a hardware programmer and a full dump to recover.**

## Recovery (what actually works)

Software recovery from ADFU is **not possible** on this device:

- BROM ADFU supports memory read/write, payload exec, NAND **read and erase**.
- BROM ADFU does **not** implement NAND `program` (vendor `fwsc` binary is MIPS-only and
  does not run on this ARM ATJ2157 device; ADFU CBW write commands 0x05/0x06/0x0A are
  rejected or time out).
- The device's own flasher (menu → 升级固件) can write NAND, but it needs a working boot
  chain, which is exactly what got destroyed.

Recovery therefore requires a **NAND programmer** (CH341A + TSOP-48 adapter or similar)
and the boot-area restore image:

- `dumps/rawndan-block0000-9blk.bin` — raw NAND blocks 0..8 **including OOB/ECC** (18,874,368 B)
- Write the first 5 blocks (10,485,760 B, blocks 0..4 = MBREC + BREC) back at address 0.

The original, valid MBREC/BREC records are also published here:

- `dumps/mbrec0.bin` (1024 B, valid, checksum 0x2763)
- `dumps/brec0.bin` (88,576 B)

## What was verified to work before the brick

- NAND full read: complete raw backup (73 MB total across regions)
- NAND block erase via self-written register sequence (returns 0)
- Page read + OOB tag
- **Device's own upgrade menu can write NAND** when the package contains:
  `FLASH_IDBIN` + `MBREC BIN` + `BRECFxxxBIN` + `FWIMAGE FW`
  (packages without MBREC/BREC fail at 10% with “升级失败”)

## Warning summary

| Do | Don't |
|---|---|
| Back up the full NAND (raw, with OOB) first | Don't flash a package with unverified MBREC/BREC entries |
| Keep the device's own upgrade path as rollback | Don't assume “upgrade success” on screen means bootable |
| Test with LFI-only changes when possible | Don't trust ADFU for NAND writes on ATJ2157 |

## License / liability

Published for research and to warn others. Flashing this package **will brick** an
otherwise healthy device. No warranty. The author already destroyed one unit with it.
