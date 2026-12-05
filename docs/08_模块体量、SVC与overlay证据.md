# 08 · 模块体量核算、SVC 系统调用与 overlay 证据（第四轮逆向）

本轮新增两个工具：`tools/analyze_layout.py`（模块体量核算 + 内核服务表映射）、
`tools/scan_svc.py`（SVC 调用扫描 + KER_INIT 向量表解码）。

## 1. 每个模块到底有多少「装不进头」的字节

对 55 个 yqhx 模块做账：头部只描述 code / data / extra / bss 四段，
其余字节记为「追加区（unaccounted）」。

| 类型 | 典型模块 | 文件大小 | 头描述段结束 | 追加区占比 |
| --- | --- | --- | --- | --- |
| AP | MUSIC.AP | 197,632 | 12,728 | **93.6%** |
| AP | VIDEO.AP | 129,024 | 14,740 | 88.6% |
| AP | MAINMENU.AP | 140,288 | 22,816 | 83.7% |
| AP | FWUPDATE.AP | 68,608 | 12,500 | 81.8% |
| 驱动 | DRV_UI.DRV | 64,512 | 41,984 | 34.9% |
| 驱动 | KERNEL.DRV | 74,240 | 67,584 | 9.0% |
| 算法 | AEMP3.AL | 22,528 | 21,532 | 4.4% |
| 算法 | ADAPE.AL | 18,432 | 7,140 | 61.3% |

**结论：所有 `.AP` 的绝大部分体积都在追加区。** 追加区不是垃圾——里面有可执行 Thumb 代码、
共享框架的 SVC 调用、字符串、表，以及指向 SRAM 的绝对地址。

## 2. 追加区里有「绝对跳转 thunk」，指向 SRAM 窗口

以 ALARM.AP 偏移 0xCBC8 为例：

```
00cbc8: 40 f2 1b 1c  c0 f2 11 0c  60 47   ; movw r12,#..; movt r12,#0x0011; bx r12
00cbd2: 40 f2 05 1c  c0 f2 11 0c  60 47
00cbdc: 40 f2 0d 1c  c0 f2 11 0c  60 47
```

`movt r12,#0x0011` + `bx r12` = **跳到 0x11xxxx（SRAM 顶部的 overlay 窗口）** 的长跳转 stub。
同样的模式在多个 AP 里重复出现，说明追加区里的代码是**按 overlay 机制链接**的：
代码平时不在 RAM，被调用时由某个加载器换入 SRAM。

也就是说 `.AP` 文件 = **入口 code + data + 一批 overlay bank 镜像**。
yqhx 头只描述入口段；bank 清单还没有找到（头里没有对应字段）。

## 3. SVC 系统调用 ABI

AP 的入口 stub 调用的「函数」其实是 SVC 包装：

```
0x110314: svc #0xf ; svc #0xb ; svc #0x41
0x11032a: svc #0x10 ; svc #7 ; svc #9 ; svc #0xa ; svc #8 ; svc #1 ; svc #0x41 ; svc #0x43 ; svc #0x45 ; svc #0
```

即 **ARMv7-M 的 `svc #imm8` 是这套固件的内核服务调用 ABI**（对应 ATJ2127 时代的
MIPS `li v1,<id>; break 0` 机制）。

全固件扫描（`0xDFxx` 编码）结果要点：

| 模块 | SVC 处数 | 备注 |
| --- | --- | --- |
| MAINMENU.AP | 173 | 含 0x242×51 等 |
| MUSIC.AP | 147 | 含 0x20×11、0x46×17 |
| KERNEL.DRV | 87 | 内核自身也用 SVC |
| DRV_UI.DRV | 58 | |
| PLAYLIST.AP | 69 | 含 0x20×6、0x46×3 |

**每个模块都出现同一组低号 SVC**：`0,1,2,6,7,8,9,10,11,15,16,17`（各 1 次）——
这说明所有模块都静态链接了同一段框架初始化代码，签名完全一致。

> 注意：对纯数据文件（`.STY`/`.TBL`/`.FON`/`.DIC`）的字节扫描会命中假阳性，
> 所以「SVC 编号 → 内核函数」的映射必须用内核 SVC 分发器交叉验证，不能只看统计。

## 4. KER_INIT.BIN 的 13 个服务入口

KER_INIT.BIN 开头 0x34 字节是一张跳转表，每条 4 字节，都是 `bl` 到 KER_TEXT 的函数：

```
vec[0]  @0x119F80: bl 0x11A0F2      vec[7]  @0x119F9C: bl 0x11A78A
vec[1]  @0x119F84: bl 0x11A124      vec[8]  @0x119FA0: bl 0x11A0B4
vec[2]  @0x119F88: bl 0x11A540      vec[9]  @0x119FA4: bl 0x11A22C
vec[3]  @0x119F8C: bl 0x11A06C      vec[10] @0x119FA8: bl 0x11A33C
vec[4]  @0x119F90: bl 0x11A07C      vec[11] @0x119FAC: bl 0x11A080
vec[5]  @0x119F94: bl 0x11A218      vec[12] @0x119FB0: bl 0x12BF00
vec[6]  @0x119F98: bl 0x11A328
```

地址全部落在 KER_TEXT 段（0x119F80–0x11DF80），只有 vec[12] 指向 0x12BF00（另一区域，待查）。
这 13 个入口就是内核对外服务的固定入口向量；模块侧的 `svc #N` 最终应落到这里或
KER_TEXT 内的 SVC 分发器（下一步验证）。

## 5. KER_DATA.BIN = 内核服务指针表

1024 字节中 81/256 个 32 位字指向 KER_TEXT（0x11Axxx–0x11Dxxx），其余是 0 或
`01 04 80 0f` 形式的编码值。已按 KER_TEXT 函数边界做了归档（`analysis/layout.json`
的 `kernel_services`），可作为后续给每个指针命名的骨架。

## 6. 下一步（明确的技术依赖）

1. **找 bank 表**：yqhx 头没有；需要从「第二级加载器」入手——即谁把 overlay 镜像从
   `.AP` 文件搬进 0x11xxxx 窗口。目前已知入口只有第一级加载器（只搬 code/data）。
   候选位置：追加区头部的稀疏记录（0x800–0x2800，12 字节周期、三块共享），
   或 `MANAGER.AP` 的名字表附近（0x4800 的小索引函数）。
2. **SVC 分发器**：在 KER_TEXT 里找读栈上 PC、取 `svc` 立即数、查表的代码，
   建立 `svc #N → 内核函数` 映射。
3. **RU3 解析路径**：等 SVC 映射和 bank 表出来后再定位，否则容易把数据当代码。

复现：

```bash
python tools/analyze_layout.py <unpacked> --json layout.json
python tools/scan_svc.py <unpacked> --json svc-inventory.json
```
