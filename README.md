# mrobo C5（ATJ2157）实机固件提取与逆向分析

> 一套**只读、不拆机**的 Actions ATJ2157 播放器固件提取工具与逆向文档。
> 目标设备：mrobo C5（深圳市美博电子，标称 8 GB，屏幕版本 `V2-26-05-23`）。
> 本仓库**不含固件本体**，原因见 [FIRMWARE.md](FIRMWARE.md)；提取步骤见 [docs/05_实机固件提取完全指南.md](docs/05_实机固件提取完全指南.md)。

## 这是什么

2026-12-05 在一台自有的 mrobo C5 上完整走通了一条不拆机的固件提取链路：

```
普通 USB(10D6:1101) --SPTI--> ADFU(10D6:10D6)
  --BootROM 0xCC/0x13/0x21/0x20--> adfus(RAM 0x118000)
  --nandread(RAM 0x11E000)--> MBREC / BREC / LFI 双副本
  --fwhelper--> 133 个固件文件 / 55 个 yqhx v4.0 模块
```

得到的成果（全部可复核）：

| 项 | 结果 |
| --- | --- |
| SoC / 指令集 | Actions ATJ2157，**ARMv7-M（Thumb/Thumb-2）** |
| NAND | 页 8192 B、256 页/块、4096 块 = **8 GiB** |
| 固件容器 | LFI `0x0FF0AA55`，版本串 `1.101.56` |
| 固件大小 | **24,817,664 字节**，133 文件，头/目录/逐文件校验全过 |
| 模块 | 55 个 yqhx v4.0（驱动 18 / 算法 16 / 程序 21），overlay 分组 0–15 |
| 界面资源 | RU3 `.STY` 容器解出，导出 **1,079 张 RGB565 → PNG** |
| 曲库 | `.LIB` 索引格式逐字节验证，与 `PLAYLIST.AP` 预分配表双向对上 |
| 实机身份 | `V2-26-05-23` / `MB_M3_215A` 均能在固件中定位到 |

## 仓库结构

```
├─ docs/
│   ├─ 01_固件架构与模块.md        LFI / yqhx / NAND / 55 模块清单
│   ├─ 02_界面资源格式.md          RU3 容器与图片导出
│   ├─ 03_曲库机制.md              .LIB 格式与固件对应
│   ├─ 04_可修改点与验证记录.md    可改点、验证、风险、未完成项
│   ├─ 05_实机固件提取完全指南.md  ★ 从零开始的完整提取步骤（含全部危险步骤）
│   ├─ 06_模块结构与字符串交叉引用.md  模块布局、STY 引用、.LIB 表定位
│   ├─ 07_内核加载器与模块注册表.md  加载器、AP 注册表、内核服务表
│   ├─ 08_模块体量、SVC与overlay证据.md  overlay thunk、SVC ABI、KER_INIT 入口
│   ├─ 09_SVC系统调用表.md                KER_DATA 256 项分发表 + 首批函数命名
│   ├─ 10_内核启动路径与RAM布局.md         KER_INIT 启动流程、内核数据区、0x12xxxx 疑点
│   ├─ 11_ADFU_RAM全景与内核基址修正.md     RAM 至少 1.25MB、KER_INIT@0x108000、FAT 缓存
│   ├─ 12_STY资源类型全解_位图与语言表.md   kind=1 语言表、28 语言槽、1003 张位图
│   ├─ 13_CONFIG_BIN编译格式.md            cfg 容器、range/enum/string 编码、安全改法
│   ├─ 14_LFI重打包.md                    等长替换 + 三层校验，round-trip 哈希一致
│   ├─ 15_改UI文案全链路演示.md           改文案→重打包→读回，全链路验证
│   ├─ 16_变长重打包.md                   任意尺寸替换与 payload 重排（研究用镜像）
│   └─ 17_交付终检报告.md                 15/15 自动检查全过
├─ tools/
│   ├─ extract_atj2157.py          实机提取驱动（分阶段可重跑）
│   ├─ build_arm_payloads.py       Zig 交叉编译 ARM payload
│   ├─ inventory_lfi.py            LFI 校验 + 文件清单
│   ├─ parse_boot_records.py       MBREC/BREC 解析
│   ├─ sty_tool.py                 RU3 .STY 解析与图片导出
│   └─ check_device_music_lib.py   .LIB 实机交叉验证
├─ manifests/                      哈希与结构清单（不含二进制内容）
├─ logs/                          脱敏后的关键操作日志
├─ FIRMWARE.md                     固件为什么不随仓库分发
└─ LICENSE                         MIT（仅覆盖本仓库原创代码与文档）
```

## 快速开始

```bash
# 1) 离线校验一份 LFI 固件（不需要设备）
python tools/inventory_lfi.py firmware.bin --json out.json
# 期望: header_ok=True dir_ok=True files=133 modules=55 problems=0

# 2) 解析引导记录（把 mbrec0.bin / brec0.bin 放到 nand-dump/）
python tools/parse_boot_records.py

# 3) 导出界面资源
python tools/sty_tool.py scan unpacked
python tools/sty_tool.py extract unpacked/LOGO.STY out --png
```

实机提取（**需要你自己的设备、管理员权限，且请先读完风险表**）：见 [docs/05](docs/05_实机固件提取完全指南.md)。

## 依赖与致敬

- [actions_flash](https://github.com/kilicdev/actions_flash) —— ADFU 协议、payload、fwhelper 的上游实现
- [atj2127decrypt](https://github.com/nfd/atj2127decrypt) —— Actions 固件容器解包
- [Rockbox atjboottool](https://github.com/Rockbox/rockbox/tree/master/utils/atj2137/atjboottool) —— AFI/FW 格式参考
- Zig 0.15.2、Capstone 5.0.7

本仓库不含上游代码，只通过 URL 引用；使用上游代码请遵守其各自的许可。

## 安全边界

- 提取全程**只读**：不写 NAND、不擦除、不加载厂商刷写驱动、不拆机、不碰 SWD/EJTAG。
- 两次 ADFU 挂死均通过物理断电恢复，NAND 内容未受影响（详见 docs/05 与 docs/04）。
- 任何时候**不要公开发布固件本体**：固件 `LEGAL.TXT` 写明 `All rights reserved`，且含 WMA/AAC/MP3 等受限编解码模块。

## License

原创工具与文档：**MIT**（见 LICENSE）。固件及任何提取出的二进制资产不在此列。

---

## ⚠️ 2026-12-06 更新：固件与失败升级包已公开（含变砖事故）

应机主要求，仓库现已包含完整固件转储、构建工具和**导致设备变砖的升级包本体**：

- 入口：[`firmware-and-failure/README.md`](firmware-and-failure/README.md)
- 变砖事故与根因：[`FAILED_UPGRADE_WARNING.md`](firmware-and-failure/FAILED_UPGRADE_WARNING.md)
- 失败包：`firmware-and-failure/UPGRADE_v2_full_BRICKED.bin`
  （sha256 `7DC0D80A204048D90DC43C83F2C67092A0306434CAD5CA444C336299B27D37F6`）
- 恢复镜像：`firmware-and-failure/dumps/rawndan-block0000-9blk.bin`（blocks 0..8，含 OOB）

事故一句话：升级包写入 `MBREC` 条目时把 block0 page0 写坏（校验 stored 0x2763 / calc 0xE72F），
BROM 校验失败后直接进 ADFU，设备黑屏；ATJ2157 的 BROM **不能** program NAND，
软件无法回写，只能拆机用 NAND 编程器恢复。详见警告文档。
