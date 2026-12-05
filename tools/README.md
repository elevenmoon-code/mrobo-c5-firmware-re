# tools

| 脚本 | 用途 |
| --- | --- |
| `extract_atj2157.py` | 实机提取驱动：switch / brec / lfi / mem / reset / verify 分阶段可重跑。**每次调用强制前置 `chip 2157 blk_size 0x4000`**（见 docs/05 事故复盘）。 |
| `build_arm_payloads.py` | 用 Zig 0.15.2 交叉编译 `adfus/nandread/nandhwsc`（thumb-freestanding-eabi, cortex_m3），输出带 SHA-256 的清单。 |
| `inventory_lfi.py` | LFI 校验 + 133 文件清单（偏移/长度/校验和/yqhx 头），不依赖设备。 |
| `parse_boot_records.py` | 解析 MBREC/BREC：NAND 几何、固件大小、校验和。 |
| `sty_tool.py` | RU3 `.STY` 解析与 RGB565 → PNG 导出。 |
| `check_device_music_lib.py` | 读取实机 `J:/MUSIC.LIB` 并与逆向出的格式对账。 |

运行环境：Windows + Python 3.11；实机操作需管理员权限。
| `scan_module_strings.py` | 全固件字符串交叉引用：按 UI 容器 / 曲库 / 升级 / 板级 / 文件系统 / USB / 蓝牙分组输出 JSON。 |
| `disasm_module.py` | 反汇编 yqhx 代码段（ARM Thumb），解析 PC 相对字面量并尝试解析为模块内指针；`--summary` 汇总所有模块入口与调用。 |
| `analyze_module.py` | 全量 Thumb 反汇编：非法码跳过、函数切分、PC 相对字面量解析为 code/data 指针，输出标注文本 + JSON。 |
| `analyze_layout.py` | 模块体量核算（头部描述段 vs 追加区）+ 内核服务表映射。 |
| `scan_svc.py` | 扫 SVC 调用（0xDFxx）并解码 KER_INIT 服务入口向量表。 |
| `map_syscalls.py` | 把 KER_DATA.BIN 的 256 项 SVC 分发表映射到 KER_TEXT 处理函数并标注已知库函数。 |
| `sty_scan.py` | 逐槽位独立校验 STY，导出全部可解 RGB565 位图并去重。 |
| `sty_strings.py` | 提取 STY kind=1 的 UTF-16LE 语言字符串表（28 语言槽）。 |
| `config_tool.py` | 解析/修改 CONFIG.BIN（cfg 容器 + range/enum/string 编码），支持 --set 打补丁。 |
| `lfi_repack.py` | LFI 重打包：等长替换文件并重算逐文件/目录/头三层校验。 |
| `sty_patch.py` | 原地替换 STY 语言表中的一条 UTF-16LE 文案（长度不超槽位，不改文件大小）。 |
| `lfi_rebuild.py` | 变长重建 LFI：任意尺寸替换 + payload 重排 + 三层校验（零改动 round-trip 与原件逐字节一致）。 |
| `verify_delivery.py` | 交付终检：清单哈希、全部 LFI 校验、补丁回读、资源计数、ZIP 完整性。 |
