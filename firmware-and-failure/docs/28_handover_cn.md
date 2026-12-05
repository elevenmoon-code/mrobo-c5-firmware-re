# 28 · mrobo C5 项目完整交接文档

> **2026-12-06 复核以 [29_救砖复核与售后交接.md](29_救砖复核与售后交接.md) 为准。** 两份 BREC 回读均未通过原采集工具的校验。本文的 MBREC 损坏判断证据不足，`restore-boot-blocks0-4.bin` 只含 NAND 页主数据。请勿按下文的编程器步骤使用该文件。

> 生成时间：2026-12-06 01:4x（Asia/Shanghai）
> 设备当前状态：**无法开机（黑屏），ADFU 模式可枚举 10d6:10d6；MBREC 被升级写坏，软件无法修复，需编程器恢复。**

---

## 0. 项目地址（所有文件在这里）

```
F:\AAAAAGPTwork\results\mp3-firmware\
├─ atj2157-build\            # 固件工作目录
│  ├─ actions_dump2.exe      # ADFU/MSC 工具（读 NAND、读内存、加载 payload）
│  ├─ adfus.bin              # ADFU bridge（加载到 0x118000）
│  ├─ nandread.bin           # 读 NAND payload（0x11E000）
│  ├─ nandwrite.bin          # 擦/写/读 payload（0x11E000）
│  ├─ nandtest*.bin          # 各种写测试 payload
│  ├─ fw_unpacked\           # LFI 解包出的 133 个文件（含 FWUPDATE.AP/NAND.DRV/CONFIG.TXT 等）
│  ├─ nand-dump\             # ★ 全部 NAND 原始转储与镜像
│  └─ stage-results\         # 实验输出
├─ analysis\                 # 分析产物、升级包、恢复镜像
├─ tools\                    # Python 工具（构建升级包、ADFU 读写、发邮件）
├─ docs\                     # 文档（24/25/26/27/本文）
├─ PROGRESS.md               # 全程实验记录（追加式）
└─ extract_atj2157.py        # SPTI 切换 ADFU 工具
```

备份（第二份）：
```
H:\MP3\固件工程备份_2026-12-05\
```

---

## 1. 设备信息（实测）

| 项 | 值 |
|---|---|
| 型号 | mrobo C5（Digital audio hifi player） |
| SoC | Actions ATJ2157（ARMv7-M / Thumb-2） |
| NAND | 页 8192B，256 页/块，4096 块，共 8GiB |
| Flash ID | `2c 88 04 4b a9` |
| USB 正常模式 | `10d6:1101`，MSC，卷符 J:（FAT32，8,409,579,520 字节） |
| USB 恢复模式 | `10d6:10d6`（ADFU / BROM） |
| NAND 控制器 | `0xC0150000` |
| DMA 控制器 | `0xC0070000` |
| 内核 NAND 代码 | 常驻 0x114000-0x120000（BROM 内） |

### NAND 布局（已验证）

| 区域 | 物理块 | 说明 |
|---|---|---|
| MBREC | 0-2 | Stage1 引导 + 副本，BROM 校验 |
| BREC | 3、4 | Stage2 引导两份（内容相同） |
| LFI 副本 A | 4066, 4068-4078 | 主固件镜像（12 块） |
| LFI 副本 B | 53, 4067, 37-46 | 备份固件镜像（12 块） |

LFI 容器：magic `0x0FF0AA55`，版本串 `1.56`，目录 0x200 起 32 字节条目，133 个文件。

---

## 2. 关键逆向结论

### 2.1 内核 NAND 函数（ADFU 下代码在、数据被清 0x5A）

| 功能 | 地址 | 说明 |
|---|---|---|
| erase | `0x114698` | 参数 r0、r1(物理块号)，rowaddr=block*256 |
| program | `0x114C44` | 参数为 req 结构（见下） |
| program 前处理 | `0x11615A` | 由 req+conf 生成 prepared@0x2037E0 |
| ECC 锁/flush | `0x1151E6` / `0x115122` | program 前调用 |
| DMA 初始化 | `0x1102CC` | r0=0 读通道([0xC0070200]=0x9600, [0xC0070000]=0x20002)；r0=1 写通道([0xC0071000]=0x20000, [0xC0070000]=0x4000400) |

program 请求结构（由 NAND.DRV 反汇编确认）：
```
req[0x00] = 数据指针
req[0x04] = tag 指针（8 字节）
req[0x08] = u16 tag/物理块号
req[0x0a] = u16 块内页号
req[0x0c] = 0
req[0x0d] = 扇区内偏移 & (conf[0xc]-1)
req[0x0e] = conf[0xc]（=0x10=每页扇区数）
rowaddr = block*256 + page
```
program 内部寄存器序列：`[0x38]=(old&~0xF00)|0x300|(ecc<<8)` → 写 tag 到 `[0x4C]/[0x50]` → 命令 `[0x20]=0x80,[0x24]=0x6C,[0x28]=0x8585,[0x2C]=0x7565,[0x30]=0x10,[0x34]=0x60` → `[0x38]|=3` → DMA 描述符 `0xC0070400=0x9800`、源地址、`0xC0150010`、长度（扇区数）→ 等 `[0xC0150004]` bit31 清零。

### 2.2 设备自带升级程序（关键！）

- 文件：`atj2157-build\fw_unpacked\FWUPDATE.AP`（68,608 字节，ARM Thumb）
- 入口：设备菜单 **设置 → 升级固件**（由 `SETTING.AP`/`TOOLS.AP` 提供 UI 与调用逻辑，它们内含 `UPGRADE.HEX`、`nand.drv` 字符串）
- 期望文件名（从 FWUPDATE.AP 字符串区恢复）：
  - FAT 短名：`UPGRADE HEX`（=UPGRADE.HEX）、`UPGRADE~.HEX`、`FWIMAGE FW `（=FWIMAGE.FW）、`FLASH_IDBIN`（=FLASH_ID.BIN）、`BTUPG   HEX`（=BTUPG.HEX）
  - UTF-16：`UPGRADE.HEX`、`UPGRADE~.HEX`、`BTUPG.HEX`
  - 其它：`WAIT REBOOT`、`CARDBREC`
- **升级文件是二进制 FWU 容器**（`atj2127decrypt/decrypt.c` 直接按二进制读，AFI 目录在偏移 0x200），不是 Intel HEX 文本
- 触发方式：把 `UPGRADE.HEX` 放设备内部存储根目录（J:\），进菜单 设置→升级固件，选择文件→是→自动升级

### 2.3 升级包结构（我们最终成功的那版）

参考厂商包（`clipsport-1.43-reference.hex`，ATJ2127）：目录含 FWSCF644..F654BIN、CARDFWSCBIN（MIPS，本机不可用）、MBREC BIN、BRECF644..F654BIN、CARDBRECBIN、FLASH_IDBIN、FWIMAGE FW。

**★ 关键结论：升级包里必须包含 `MBREC BIN` 和 `BRECFxxxBIN` 条目，只有 FLASH_IDBIN+FWIMAGE 会 10% 失败。**

我们成功的包（`analysis/UPGRADE_v2_full.bin`，24,978,432 B，sha256 `7dc0d80a204048d9...`）条目：
```
#01 FLASH_IDBIN  type=` off=0x004000 len=35840
#02 MBREC   BIN  type=M off=0x00cc00 len=1024     ← 设备 mbrec0.bin
#03 BRECF644BIN  type=B off=0x00d000 len=88576  sub=0xf644  ← 设备 brec0.bin
#04 FWIMAGE FW   type=I off=0x022a00 len=24817664
```
构建脚本：`tools\build_upgrade_v2.py`（复用 `tools\build_upgrade_atj2127.py` 的加密/目录逻辑）
验证：`analysis\refharness32.exe <pkg>` → `RESULT: ACCEPTED`，body checksum 与目录一致。

---

## 3. 做了什么、结果如何（实验矩阵）

| 实验 | 结果 |
|---|---|
| NAND 全量读取 | ✅ 73MB 原始备份，LFI 双副本重建一致 |
| 块擦除（自研寄存器序列） | ✅ 实机 ret=0 |
| 页读 + OOB tag | ✅ |
| 自研 program（DMA 描述符 0x9800） | ❌ DMA 完成但 NAND [0xC0150004] bit31 不释放 |
| ECC 0x00-0x1F 全枚举、关 ECC | ❌ 无效 |
| [0xc]=0x200/0x400、tag 值、内核 flush | ❌ 无效 |
| DMA 写通道初始化 0x1102CD(1) | ❌ 无效 |
| DMA 长度单位（扇区/字节）、寄存器写序 | ❌ 无效 |
| DMA 源 0x11A000 / 0x200000 / 0x300000（别名） | ❌ 无效 |
| PIO 直写 0xC0150010 | ❌ 状态不变 |
| 直调内核 program（helper 参数 row=1024/len=8192 正确） | ❌ 返回 1，页面不变 |
| 自建 conf 调内核 program | ❌ 控制器挂起 |
| **设备菜单升级（补 MBREC+BREC 的 v2 包）** | ✅ **0%→90%→升级成功** |
| 升级后启动 | ❌ 黑屏，BROM ADFU（MBREC 损坏） |
| ADFU CBW 0x05/0x06/0x0A 直接写 NAND | ❌ CSW status=0x02 或 USB 超时 |
| block100（普通块）program 测试 | ❌ 擦除成功、写入 ret=1 → BROM 根本不能 program |

### 结论

- **BROM 的 ADFU 只能读/擦/写 RAM，不能写 NAND program**（需要厂商 fwsc，而 fwsc 是 MIPS，架构不匹配）
- **设备自身升级程序能写 NAND**（已在正常模式验证成功写入 LFI），但它依赖启动链
- 当前 MBREC 损坏 → 启动链断 → 无法再进升级菜单 → 软件无法回写

---

## 4. 当前故障根因（重要）

升级 v2 包时，`MBREC BIN` 条目被升级程序写坏：

```
原始 mbrec0.bin 前 32B: 92 d6 5a 03 04 10 03 2a 04 18 00 00 00 01 00 20 ...
当前 block0 page0 前 32B: 63 27 c0 99 f6 e2 96 bf 13 0f 58 58 58 59 d7 f7 ...
对比：8192 字节中仅 6 字节相同
MBREC 校验：stored=0x2763，calc=0xE72F（不匹配）
```

BROM 找不到有效 MBREC → 直接进入 ADFU（10d6:10d6）→ 屏幕黑屏。

> 推测：升级程序写 MBREC 的偏移/长度语义与我们提供的 1024B 文件不匹配（可能要求整页 8192B 或不同偏移），导致 block0 page0 被写坏。**LFI 本身写入是成功的**（block4066 page0 回读 8192B 与原始备份逐字节一致）。

---

## 5. 恢复方案

以下保留原交接方案供追溯。恢复前使用 [29_救砖复核与售后交接.md](29_救砖复核与售后交接.md) 的证据和文件说明。

### 方案 A（推荐）：NAND 编程器

- 硬件：CH341A 编程器 + TSOP-48 转接座（几十元）
- 恢复镜像（已生成）：`analysis\restore-boot-blocks0-4.bin`（10,485,760 字节 = NAND blocks 0-4 原始数据，含 OOB）
- 来源：`atj2157-build\nand-dump\rawndan-block0000-9blk.bin`（18,874,368 字节 = blocks 0-8）
- 步骤：拆机 → 取下 NAND（TSOP-48）→ 编程器写入 `restore-boot-blocks0-4.bin` 到芯片地址 0 → 装回 → 开机
- 若需要整片恢复：备份覆盖 blocks 0-8、35-36、37-46、53、4066-4078；其余块无备份（原厂未读），但 LFI/引导区已足够恢复启动

### 方案 B：同型号 PC 升级工具

- 需要 ATJ2157 的厂商升级工具（含 ARM 版 fwsc）
- 公开渠道未找到；若能从卖家/维修渠道拿到，可在 ADFU 下直接救

### 方案 C：维修店

- 带编程器的维修店可代为写入上述恢复镜像

---

## 6. 关键文件清单

### 备份/镜像（`atj2157-build\nand-dump\`）

| 文件 | 大小 | 说明 |
|---|---|---|
| `rawnand-block0000-9blk.bin` | 18,874,368 | blocks 0-8 原始（含 OOB） |
| `rawndan-block4066-13blk.bin` | 27,262,976 | blocks 4066-4078 原始 |
| `rawndan-block0037-10blk.bin` | 20,971,520 | blocks 37-46 |
| `rawndan-block0035-2blk.bin` | 4,194,304 | blocks 35-36 |
| `rawndan-block0053-1blk.bin` | 2,097,152 | block 53 |
| `mbrec0.bin` / `mbrec1.bin` | 1,024 | 原始 MBREC 记录（有效） |
| `brec0.bin` / `brec1.bin` | 88,576 | 原始 BREC |
| `lfi_repaired.bin` | 24,817,664 | 重建的 LFI（与原始页0一致） |
| `lfi_raw.bin` | 50,331,648 | LFI 原始双副本转储 |
| `lfi-inventory.json` | | LFI 文件清单 |

### 升级包（`analysis\`）

| 文件 | 大小 | 说明 |
|---|---|---|
| `UPGRADE_v2_full.bin` | 24,978,432 | ★ 成功写入设备的包（原镜像 LFI + MBREC + BREC） |
| `UPGRADE_v2_btname.bin` | 24,978,432 | 含改蓝牙名 LFI 的同结构包（未使用） |
| `UPGRADE_orig_lfi.bin` | 24,888,832 | 仅 FLASH_ID+FWIMAGE（10% 失败版本） |
| `UPGRADE_v_*.bin` | 各约 24.8MB | 历史变体 |

### 工具（`tools\`）

| 文件 | 用途 |
|---|---|
| `build_upgrade_atj2127.py` | ATJ2127 格式升级包构建（目录加密/body 加密） |
| `build_upgrade_v2.py` | ★ 含 MBREC/BREC 条目的 v2 构建脚本 |
| `verify_upgrade_atj2127.py` | 包校验（注意：大 body 会误报，需用 refharness 复核） |
| `adfu_flash_write.py` | ADFU CBW 原始写尝试（BROM 不支持，失败） |
| `devflash.py` | ADFU 读写封装 |
| `send_mail.py` | 进度邮件 |

### 文档（`docs\`）

- `24_自主写Flash路径.md`：ADFU 写路径细节
- `25_写路径逆向总结.md`：全部失败实验与结论
- `26_FWUPDATE-AP分析.md`：升级程序分析
- `27_项目记录.md`：项目总记录
- `28_交接文档.md`：本文

---

## 7. 当前设备状态与最后操作

- 设备：黑屏，插 USB 枚举 `10d6:10d6`（ADFU）；BROM 在多次实验后可能超时，需拔插 USB 复位
- 最后一次操作：`Disable-PnpDevice`/`Enable-PnpDevice` 复位 USB（设备未自动重枚举）
- 建议：不要再做软件尝试，直接走编程器方案 A

## 8. 致谢与教训

- 教训 1：升级包**必须**包含 MBREC/BREC 条目，否则 10% 失败
- 教训 2：MBREC 条目写入语义（长度/偏移）未完全确认，直接用 1024B 原始记录导致 block0 被写坏——这是本次变砖的直接原因
- 教训 3：BROM ADFU 不具备 NAND program 能力，所有"ADFU 直接写"尝试均不可行
- 教训 4：设备自身升级能写，但依赖完整启动链；**改固件前应先确认回滚路径**
