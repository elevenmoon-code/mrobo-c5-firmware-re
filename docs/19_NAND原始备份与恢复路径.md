# 19 · NAND 原始备份：完成、验证与恢复路径

目标 ①「全可恢复的 NAND 原始备份」已完成。本文件记录备份范围、tag 链解码、验证结果与恢复步骤。

## 1. 备份方法

用自研 `nandread.bin` payload 逐页读取原始 NAND（**不依赖厂商 fwsc 驱动**），
主机工具 `actions_dump2.exe` 的 `dump_nand` 命令（本轮修复了 `dump_nand()` 从不打开输出文件的 bug）。

```bash
actions_dump2.exe --id 10d6:10d6 chip 2157 blk_size 0x4000 \
  simple_switch 0x118000 adfus.bin \
  dump_nand nandread.bin 0 2304        rawnand-block0000-9blk.bin \
  dump_nand nandread.bin 9472 2560     rawdan-block0037-10blk.bin \
  dump_nand nandread.bin 13568 256     rawdan-block0053-1blk.bin \
  dump_nand nandread.bin 1040896 3328  rawdan-block4066-13blk.bin \
  dump_nand nandread.bin 8960 512      rawdan-block0035-2blk.bin
```

## 2. 备份文件（5 个，共 73,400,320 字节 = 70.0 MiB）

| 文件 | 字节 | SHA-256 |
| --- | --- | --- |
| `rawndan-block0000-9blk.bin` | 18,874,368 | `3db838cd…39ce` |
| `rawndan-block0035-2blk.bin` | 4,194,304 | `b3bda715…f88b` |
| `rawndan-block0037-10blk.bin` | 20,971,520 | `cc6472d8…d8d` |
| `rawndan-block0053-1blk.bin` | 2,097,152 | `c9ee8672…f12` |
| `rawndan-block4066-13blk.bin` | 27,262,976 | `707c8df8…ef7` |

完整哈希见 `analysis/nand-backup-manifest.json`；同份备份已复制到
`H:\MP3\固件工程备份_2026-12-05\mp3-firmware\atj2157-build\nand-dump\`。

## 3. tag 链解码（关键）

`find_lfi` 扫到的 24 个 tag 块，tag 第三字节就是**逻辑块号 0–23**，对应关系：

| 逻辑块 | 物理块 | 逻辑块 | 物理块 |
| --- | --- | --- | --- |
| 0 | 4066 | 12 | 53 |
| 1 | 4068 | 13 | 4067 |
| 2 | 4069 | 14 | 37 |
| 3 | 4070 | 15 | 38 |
| 4 | 4071 | 16 | 39 |
| 5 | 4072 | 17 | 40 |
| 6 | 4073 | 18 | 41 |
| 7 | 4074 | 19 | 42 |
| 8 | 4075 | 20 | 43 |
| 9 | 4076 | 21 | 44 |
| 10 | 4077 | 22 | 45 |
| 11 | 4078 | 23 | 46 |

即：**每份 LFI 副本 = 12 个物理块，从两个独立区域交错分布**：
- 副本 A（逻辑 0–11）：物理 4066、4068–4078
- 副本 B（逻辑 12–23）：物理 53、4067、37–46

## 4. 验证结果（全部通过）

从备份按 tag 顺序重建两份 25,165,824 字节的副本：

| 验证 | 结果 |
| --- | --- |
| 重建副本 A == `lfi_raw.bin[0:0x1800000]` | **逐字节相同** |
| 重建副本 B == `lfi_raw.bin[0x1800000:0x3000000]` | **逐字节相同** |
| `lfi_raw.bin[0:24,817,664]` == `lfi_repaired.bin` | **逐字节相同** |

结论：**这 5 个 dump 文件足以按物理块号原样写回，完整恢复设备固件区**。

## 5. 恢复步骤（等写路径可用后）

1. 切 ADFU、加载 adfus
2. 用写命令按物理块写回上表 24 个块（每块 2 MiB / 256 页），内容即对应 dump 切片
3. 写回顺序建议先副本 B 后副本 A（先恢复备胎再动主胎）
4. 写前校验每块 SHA-256；写完读回比对
5. 断电重启验证开机

**当前限制**：ADFU 的 `write_flash` 与 `read_lfi` 一样依赖厂商 `fwscfNNN.bin`（我们没拿到），
所以写路径还没打通。下一步走厂商升级容器 `UPGRADE.HEX`（FWIMAGE 头 + FWDec 解密），
那是设备自己会校验、会回滚的安全路径。

## 6. 其他说明

- 物理块 35、36 的 dump 内容与 LFI 无关（随机数据），仍保留以免遗漏。
- 本次 ADFU 会话结束后 `reset` 依旧无效，设备停在 `10D6:10D6`，需要物理断电重启（已知限制）。
