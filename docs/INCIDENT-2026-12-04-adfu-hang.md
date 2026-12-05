# INCIDENT 2026-12-04 23:59 · ADFU stub 挂死

## 一句话

主机工具第二次调用时没有指定 `chip 2157`，默认走 ATJ2127/MIPS 分支，把 ARM 载荷与执行地址指到 `0xbfc1e000`（ATJ2157 上不存在的地址），触发总线错误；adfus 的 `error_vec()` 是死循环且不喂狗，ADFU 内部 USB 处理器随之停摆。设备需物理断电重启恢复。

## 时间线（Asia/Shanghai）

| 时间 | 事件 | 结果 |
|---|---|---|
| 23:57:10 | `switch_adfu_spti.py --switch` SPTI 0xCC/0xCB21 | 成功，设备变 10D6:10D6 |
| 23:57:14 | `actions_dump adfu_info` | `00 43 41 44 46 55 44 30 51 41 …`，芯片 ATJ2157 |
| 23:57:16 | `simple_switch 0x118000 adfus.bin read_brec … 0 brec0.bin` | **成功**：mbrec0 1024B，brec0 88576B，固件大小 0x17AB000 |
| 23:57:21 | 第二次进程 `read_brec … 1 …` | `unexpected status` / `exec failed` |
| 23:59 起 | 重试 + `find_lfi` | `WinUSB error -7 / Windows error 121`，随后 `error 31` |
| 00:00–00:02 | 软件 `reset` 与 120 s 看门狗等待 | 无效；10D6:10D6 节点仍在，1101 为 phantom，J: 不存在 |

## 根因

`actions_dump_winusb.c:379` · `static int adfu_chip = 0;`

- 只在 `adfu_switch()` 根据地址推断（`:648-651`），以及显式 `chip <n>` 命令时赋值。
- 每个新进程都是 0。`nandread_init()`（`:706`）在 `adfu_chip == 2157` 时才用 `0x11e000/0x11a000/0x11fff0/0x100920`，否则用 MIPS 的 `0xbfc1e000/…`。
- 第一次进程成功是因为同一条命令行里 `simple_switch 0x118000` 先把 `adfu_chip` 推断成 2157。
- 第二次是独立进程，直接把 2220 字节 ARM 载荷写到 `0xbfc1e000` → ARM 总线错误 → `adfus.c:39 error_vec()` 死循环。

## 已取得的证据（未丢失）

| 文件 | 字节 | SHA-256 |
|---|---|---|
| `atj2157-build/nand-dump/mbrec0.bin` | 1024 | `ea9c1e767e2eca8f87fdb725a1a8f6ef32e310188b57a3eece1de639a2a7f22c` |
| `atj2157-build/nand-dump/brec0.bin` | 88576 | `17f625672e1ec968c30b7c8b6a612fceac9b048d00cb1f4f13cf81f11ae39c80` |

- `mbrec0.bin` 与 2026-12-04 从 SRAM `0x101000` 读到的记录 **逐字节相同**（同哈希），互为交叉验证。
- BREC 头部校验 `0xca0b` → 计算值 `0x0000`，校验通过。
- 几何：page 8192 B，256 页/块 → 块 2 MiB；`nblock = 4096` → **8 GiB NAND**。
- 固件：`firmware_sectors = 48472` → 24,817,664 字节（0x17AB000），双副本。
- BREC 行地址：copy0 = 768，copy1 = 1024。

## 修复（已落地）

新增 `extract_atj2157.py`：**每次** `actions_dump` 调用都强制前置 `chip 2157 blk_size 0x4000`，并把提取拆成独立可重跑阶段（switch/brec/lfi/mem/reset/verify），每阶段记录 argv、退出码、耗时、输出哈希。

## 恢复步骤（需人工）

1. 拔掉播放器 USB。
2. 长按电源键约 20 秒，直到屏幕亮起出现 logo。
3. 正常开机进入主界面。
4. 重新插上 USB，等 Windows 挂载卷。
5. 跑 `python extract_atj2157.py verify`，应看到 `USB\VID_10D6&PID_1101\<usb-serial-redacted>` 与 `J:`。

## 教训

- 交叉工具一律不许依赖"上一条命令留下的进程内状态"；跨进程调用必须显式声明架构。
- 写入类命令（`write_mem`/`exec`）前先确认目标地址在目标 SoC 的内存映射内；不确定就先用 `read_mem2` 读一下。
- 物理断电重启是 ADFU 路线的最后兜底，本次未造成固件区写入（载荷只进 RAM）。
