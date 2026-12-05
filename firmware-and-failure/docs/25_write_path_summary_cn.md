# 25 · NAND 写路径逆向总结（未打通，供后续接手）

> 2026-12-05。目标：绕过设备升级器，直接用 ADFU + 自研 payload 写 NAND，实现自定义固件。
> 结论：**读/擦可用，写（program）未打通**。本文记录全部已验证事实、失败尝试与继续所需条件。

## 1. 已确认可用（实机验证）

| 能力 | 方式 | 证据 |
|---|---|---|
| NAND 全量读取 | nandread payload + actions_dump2 dump_nand | 73MB 原始备份，LFI 双副本重建逐字节一致 |
| 块擦除 | 自研寄存器序列 `[0x38]|=1` + 0xD060/0x6068 | 实机返回 0，读回 0xFF |
| 页读 + OOB tag | nandread + udata 回传 | 读到 LFI 头/BREC 头与 tag |
| ADFU bridge 加载/执行 | adfus.bin + simple_exec/write_mem | 多轮实机执行 |

## 2. 硬件与布局

- SoC Actions ATJ2157（ARMv7-M Thumb-2），NAND 页 8192B、256 页/块、4096 块 = 8GiB，flash id `2c 88 04 4b a9`
- NAND 控制器基址 `0xC0150000`；DMA 基址 `0xC0070000`
- 引导区：blocks 0-2 MBREC，blocks 3/4 BREC（两份相同）
- LFI 副本 A 逻辑块 0..11 → 物理 4066,4068-4078；副本 B 12..23 → 53,4067,37-46

## 3. 关键内核函数（ADFU 下代码驻留、数据被清）

| 函数 | 地址 | 说明 |
|---|---|---|
| nand erase | 0x114698 | 参数 (r0, r1=物理块号)，rowaddr = block*256 |
| nand program | 0x114C44 | 参数 req 结构；依赖 conf@0x203770、prepared@0x2037E0 |
| program 前处理 | 0x11615A | 由 req+conf 生成 prepared |
| ECC 锁/flush | 0x1151E6 / 0x115122 | program 前调用 |
| DMA 控制器初始化 | 0x1102CC | r0=0 读通道，r0=1 写通道（[0xc0071000]=0x20000，[0xc0070000]=0x4000400） |

program 内部：`[0x38]=(old&~0xF00)|0x300|(ecc<<8)` → tag 写 [0x4C]/[0x50] → 命令 `0x80/0x6C/0x8585/0x7565/0x10/0x60` → `[0x38]|=3` → DMA 0xC0070400（0x9800/source/0xC0150010/len）→ 等 [0xC0150004] bit31 清零。

## 4. program 请求结构（由 NAND.DRV 反汇编确认）

NAND.DRV 文件包含两段有效 Thumb 代码（0x1400-0x1B22、0x1C00-0x23D4）+ import thunk 表。

函数 0x1FDC（写页）关键逻辑：
- 入参 r0 = 线性扇区号；conf[0xc]=每页扇区数(16)，conf[0x18]=每块页数(256)
- page_in_block = (r0/16) % 256；logical_block = (r0/16)/256
- 请求结构固定放在模块数据 `0x2037C0`，tag 表指针在 `0x2036F8`（模块运行期数据）
- 字段：`req[0]=数据指针`、`req[4]=tag字节指针`、`req[8]=u16 tag/物理块`、`req[0xa]=页号`、`req[0xd]=扇区内偏移`、`req[0xe]=conf[0xc]`
- 页号==0 时先调 erase(0, tag)；随后 program(req)

## 5. 失败尝试（全部已排除）

1. 自研寄存器序列（含 DMA 描述符 0x9800）：DMA 完成但 NAND `[0xC0150004]` bit31 不释放
2. ECC 配置 0x00-0x1F 全枚举、关 ECC、`[0xc]=0x200/0x400`
3. tag 值（0 与实测 OOB `0xff88...`）、内核 `0x115E1E`/`0x115122` flush 前置
4. DMA 写通道初始化 `0x1102CD(1)`、DMA 长度单位（扇区/字节）、寄存器写顺序
5. DMA 源地址 0x11A000 / 0x200000(别名0x10000000) / 0x300000(别名0x18000000)
6. PIO 直写 NAND 数据寄存器 0xC0150010：状态无变化
7. 直调内核 program（helper 报告 rowaddr=1024/col=0/len=8192/ecc 正确）：返回 1，目标页数据不变
8. 自建 conf@0x203770 后调内核 program：控制器异常/挂起（bridge 挂死）

## 6. 阻塞根因

- ADFU 切换会把数据 RAM 清成 0x5A；内核运行期数据（含 NAND.DRV 的 `0x2036F8`/`0x2037C0`、conf 表）无法保留
- program 依赖 NAND.DRV 模块数据段（tag 表、请求结构、块映射表）与内核运行期状态，这些在 ADFU 下不存在
- 因此无论怎样构造 req/寄存器，program 都不会真正落盘（或直接挂起）

## 7. 继续所需条件（三选一）

1. **官方升级包/固件文件**：走厂商升级器路径（最稳）
2. **厂商 PC 工具**（Actions 固件更新工具）：其内部 flash 服务可写
3. **可保存 RAM 的调试通道**（JTAG/UART）：在正常模式下抓内核运行期数据，重建 NAND.DRV 数据段后即可自研写入

## 8. 交付物索引

- `docs/24_自主写Flash路径.md`、本文
- `tools/devflash.py`（init/erase/read/prog/dumpblock/writeblock）
- `atj2157-build/nandwrite.c`、`nandread` 系列 payload 源码与构建脚本
- NAND 备份：`atj2157-build/nand-dump/rawndan-*.bin`（73MB）+ `H:\MP3\固件工程备份_2026-12-05\`
- 修改/回滚镜像：`analysis/lfi-mod-block0/11.bin`、`nand-dump/lfi-orig-block0/11.bin`、`block3/4-orig.bin`
- `PROGRESS.md` 全程实验记录
