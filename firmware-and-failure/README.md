# mrobo C5 (Actions ATJ2157) — firmware, dumps, tools and post-mortem

This directory publishes everything from an attempt to modify the firmware of an
**mrobo C5** MP3 player (Actions **ATJ2157**, 8 GiB NAND). The attempt successfully
wrote a custom upgrade image through the device's own upgrade menu and then **bricked
the device**, because the package included a malformed `MBREC` entry that destroyed the
stage-1 boot record.

> **Start with [`FAILED_UPGRADE_WARNING.md`](FAILED_UPGRADE_WARNING.md).**
> `UPGRADE_v2_full_BRICKED.bin` is the exact package that bricked the unit. Do not flash
> it on a working device.

## Device facts (measured)

| Item | Value |
|---|---|
| SoC | Actions ATJ2157 (ARMv7-M, Thumb-2) |
| NAND | page 8192 B, 256 pages/block, 4096 blocks (8 GiB) |
| Flash ID | `2c 88 04 4b a9` |
| USB player mode | `10d6:1101` (MSC, FAT32 volume) |
| USB recovery mode | `10d6:10d6` (BROM ADFU) |
| NAND controller | `0xC0150000` |
| DMA controller | `0xC0070000` |

### NAND layout

| Region | Physical blocks | Note |
|---|---|---|
| MBREC | 0–2 | stage-1 boot + copies, validated by BROM |
| BREC | 3, 4 | stage-2 boot, two identical copies |
| LFI copy A | 4066, 4068–4078 | main firmware image (12 blocks) |
| LFI copy B | 53, 4067, 37–46 | backup firmware image (12 blocks) |

LFI container: magic `0x0FF0AA55`, version string `1.56`, directory at `0x200`
(32-byte entries), 133 files.

## Files

```
firmware-and-failure/
├─ FAILED_UPGRADE_WARNING.md        # read first: what bricked the device
├─ UPGRADE_v2_full_BRICKED.bin      # 24,978,432 B, sha256 7dc0d80a...
├─ UPGRADE_v2_btname_untested.bin   # 24,978,432 B, same structure, LFI with renamed BT
├─ dumps/
│  ├─ mbrec0.bin                    # 1,024 B valid MBREC record
│  ├─ brec0.bin                     # 88,576 B valid BREC
│  ├─ lfi_repaired.bin              # 24,817,664 B reconstructed LFI (1.56)
│  ├─ rawndan-block0000-9blk.bin    # 18,874,368 B raw NAND blocks 0..8, with OOB
│  └─ rawndan-block4066-13blk.bin   # 27,262,976 B raw NAND blocks 4066..4078, with OOB
├─ tools/
│  ├─ build_upgrade_v2.py           # builds package incl. MBREC/BREC entries
│  ├─ build_upgrade_atj2127.py      # ATJ2127 FWU container builder (dir + body crypto)
│  └─ adfu_flash_write.py           # ADFU CBW raw-write attempt (does not work on BROM)
└─ docs/
   ├─ 25_write_path_summary_cn.md   # every write-path experiment and why it failed
   ├─ 26_fwupdate_ap_analysis_cn.md # in-device upgrade app analysis
   └─ 28_handover_cn.md             # full handover (Chinese)
```

## What works / what does not (verified on hardware)

Works:
- Full NAND read (raw, with OOB) — 73 MB of dumps taken
- NAND block erase via self-written register sequence (returns 0)
- Page read + OOB tag
- Device's own upgrade menu writing NAND, **provided the package contains**
  `FLASH_IDBIN` + `MBREC BIN` + `BRECFxxxBIN` + `FWIMAGE FW` (without MBREC/BREC it
  fails at 10 % with “升级失败”)

Does not work:
- Any attempt to `program` NAND from BROM ADFU (self-written register sequence, direct
  call of kernel `program` at `0x114C44`, ECC/bit/tag/flush/DMA-source variants, PIO,
  ADFU CBW 0x05/0x06/0x0A) — always fails or does nothing
- Software recovery after MBREC corruption

## Key addresses (BROM, ATJ2157)

| Function | Address |
|---|---|
| NAND erase | `0x114698` |
| NAND program | `0x114C44` |
| program request helper | `0x11615A` |
| ECC lock/flush | `0x1151E6` / `0x115122` |
| DMA init (r0=0 read, r0=1 write) | `0x1102CC` |

`program` request structure (from `NAND.DRV` disassembly):

```
req[0x00] data pointer
req[0x04] tag pointer (8 bytes)
req[0x08] u16 tag / physical block
req[0x0a] u16 page inside block
req[0x0d] sector offset & (conf[0xc]-1)
req[0x0e] conf[0xc] (=0x10 sectors per page)
rowaddr = block*256 + page
```

## Upgrade package format

The in-device updater (`FWUPDATE.AP`, ARM Thumb, 68,608 B) looks for
`UPGRADE.HEX` / `UPGRADE~.HEX` / `FWIMAGE.FW` / `FLASH_ID.BIN` / `BTUPG.HEX`.
The file is a **binary FWU container** (AFI directory at `0x200`), not Intel HEX text.

Vendor reference package entries (ATJ2127 Clip Sport): `FWSCF644..F654BIN`,
`CARDFWSCBIN` (MIPS, unusable on ARM ATJ2157), `MBREC BIN`, `BRECF644..F654BIN`,
`CARDBRECBIN`, `FLASH_IDBIN`, `FWIMAGE FW`.

## Recovery

Only a hardware NAND programmer (CH341A + TSOP-48 adapter) writing
`dumps/rawndan-block0000-9blk.bin` (at least its first 5 blocks) back to chip address 0
restores the boot chain.

## Why publish this

To warn: a package that reports “upgrade success” can still brick the device if its
MBREC entry is wrong, and BROM ADFU on ATJ2157 cannot write NAND to recover it.
Back up everything, keep the stock upgrade path, and never ship a self-made MBREC entry
without verifying the exact container semantics.
