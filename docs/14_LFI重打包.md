# 14 · LFI 重打包：从「改文件」到「自洽镜像」

改完 `CONFIG.BIN`（或 STY）之后，必须把改动装回 LFI 并重算三层校验，否则升级流程会判非法。
本轮完成 `tools/lfi_repack.py`，并做了完整验证。

## 1. 需要重算的三层校验

| 层 | 位置 | 算法 |
| --- | --- | --- |
| 逐文件 | 目录项 `+0x1C` | `sum32(文件字节) & 0xFFFFFFFF` |
| 目录 | LFI 头 `+0x10` | `sum32(0x200..0x2000)`（含刚更新的文件校验和） |
| 头 | LFI 头 `+0x1FE` | `sum16(0x000..0x1FE)` |

顺序必须是：**文件 → 目录 → 头**（后一层依赖前一层的结果）。

## 2. 无替换 round-trip（正确性证明）

```bash
python tools/lfi_repack.py lfi_repaired.bin lfi_roundtrip.bin
```

结果：`sha256` 与原镜像**完全一致**（`3F37E29A…5408`），说明解析/重算逻辑与厂商工具链一致，
没有引入任何非预期字节。

## 3. 替换 CONFIG.BIN（等长替换）

```bash
python tools/lfi_repack.py lfi_repaired.bin lfi_config_patched.bin \
  --replace CONFIG.BIN=CONFIG.BIN.patched
```

结果：

| 检查 | 结果 |
| --- | --- |
| 重打包后自校验 | `valid LFI: True` |
| 独立工具 `inventory_lfi.py` 复验 | `header_ok=True dir_ok=True files=133 modules=55 problems=0` |
| 镜像差异 | 共 **6 个字节**：2 个是配置值（语言 19→2、亮度 9→5），4 个是 CONFIG.BIN 的目录校验和；另 1 字节是 LFI 目录校验和 |

改动的落点完全符合预期，没有波及任何其它文件。

## 4. 支持范围与限制（重要）

- **当前只支持等长替换**：文件长度不变 → 不需要搬移数据、不需要改目录偏移。
  这是最安全的改法，覆盖 CONFIG.BIN（固定 0xA00）和等尺寸二进制资源。
- **不支持变长替换**：STY 换图/改文案后文件长度会变，需要重建目录偏移与数据区排布；
  这会影响 NAND 上的布局，属于下一阶段工作（先做「镜像内重排」工具，再谈刷写）。
- 不改 LFI 版本串与目录项名称，保持与原厂一致。

## 5. 修改链路的当前状态

```
CONFIG.BIN（cfg 容器，148 项）      ← 已可解析/打补丁（tools/config_tool.py）
STY 资源（1003 位图 / 27,638 文案） ← 已可解析/导出（tools/sty_scan.py / sty_strings.py）
LFI 镜像（133 文件）                ← 已可等长替换 + 三层校验重算（tools/lfi_repack.py）
NAND 刷写                           ← 未做；需要用户单独授权，且需先有 ADFU 写路径验证
```

**至此「离线改出合法镜像」这条链路已经完整。真机刷写是另一件事，单独授权后再谈。**

## 6. 产物

| 文件 | 说明 |
| --- | --- |
| `analysis/lfi_roundtrip.bin` | 零改动重打包，哈希与原镜像一致 |
| `analysis/lfi_config_patched.bin` | 替换了打补丁 CONFIG.BIN 的合法镜像（演示用） |
| `analysis/lfi_config_patched-inventory.json` | 独立复验结果 |
| `tools/lfi_repack.py` | 重打包工具源码 |
