# 20 · 厂商升级容器（FWU v3）与 FWDEC 密钥材料提取

写路径的新进展：**这台机器的升级文件格式确定了，是 Actions FWU v3**；而且
厂商模块 `FWDEC.AL` 里就带着完整的解码表和 EC 曲线参数。目标②③的路打出来了。

## 1. 证据链

| 证据 | 位置 | 说明 |
| --- | --- | --- |
| FWU 签名 `11 22 33 44 55 66 77 88 99 AA BB CC DD EE FF 75` | `FWDEC.AL` 文件偏移 `0x24B0` | 与 Rockbox `fwu.c` 的 `g_fwu_signature` 完全一致 |
| v3 版本签名 `3F AD F8 B0 2E AF 67 49 B9 85 5F 63 4E 5E 8E 2E` | `FWDEC.AL` `0x2498` 附近 | 与 Rockbox `g_version[].sig2`（v3）一致 |
| `FWIMAGE FW ` / `FLASH_IDBIN` | `FWUPDATE.AP` 文件偏移 `0x5000`/`0x500C` | 解密后内层镜像的魔数/目标标识 |
| `UPGRADE HEX`（8.3 形态） | `FWUPDATE.AP` `0x4FD8` | 升级文件名 `UPGRADE.HEX` |
| `FWDec.al` | `FWUPDATE.AP` `0x3DD8` | 调 `FWDEC.AL` 做解密 |

## 2. FWDEC.AL 模块布局（yqhx）

```
code: 0x1710 字节 @ 0x303600
data: 0x04C0 字节 @ 0x133800
bss : 0x1540 字节 @ 0x133CC0
```

**data 段就是 FWU 解密用的常量表**，已逐项与 Rockbox 公开表比对：

| 表 | data 段偏移 | 内容 |
| --- | --- | --- |
| `g_decode_A_table` | `+0x000`（1024 字节） | 与 Rockbox 表**逐字节一致**（首 16 字节 `162b01e40e3dc1df0f358ff5e248a02e`） |
| `sect233k1_G_x` | `+0x424` | 8 个 dword 的 EC 基点 X 坐标，与 Rockbox 一致 |
| `g_decode_B_table` | `+0x484`（20 字节） | 与 Rockbox 表**逐字节一致** |

提取结果存于 `analysis/fwdec-tables.json`（含完整 hex）。

## 3. FWU v3 容器格式（来自 Rockbox `utils/atj2137/atjboottool`）

来源：[fwu.c](https://raw.githubusercontent.com/rockbox/rockbox/master/utils/atj2137/atjboottool/fwu.c)、
[fwu.h](https://raw.githubusercontent.com/rockbox/rockbox/master/utils/atj2137/atjboottool/fwu.h)、
[afi.c](https://raw.githubusercontent.com/rockbox/rockbox/master/utils/atj2137/atjboottool/afi.c)。

```
偏移 0x00  sig[16]   = 11 22 33 44 55 66 77 88 99 AA BB CC DD EE FF 75
偏移 0x10  u32 fw_size
偏移 0x14  u32 block_size = 512
偏移 0x18  u8  version  = 0x7E（v3）
偏移 0x19  u8  unk      = 0xE1（v3）
偏移 0x1A  sig2[16]   = 3F AD F8 B0 ...
偏移 0x2A  crypto_hdr：field0[16] + u8 unk(=3) + key[32]
之后       pt_rG（ECIES 随机点 x/y）+ 填充 + sector0 尾部
块 A      1024 字节（ECIES 公钥 + 混淆参数）
块 B      512 字节（ECIES 私钥 + 校验）
主体      RC4(key=32B session key) 加密的 AFI/内层镜像
尾部      FwuTail（flags=0x55AA55AA、desc="FwuTail"、fw_checksum、fwutail_checksum）
```

解密流程（Rockbox 已完整公开）：

1. 用 `g_decode_A_table`/`g_decode_B_table` 解开块 A/块 B 的混淆，取出 ECIES 公私钥；
2. ECIES（sect233k1）对 crypto_hdr.key 做异或，得到 32 字节 session key；
3. RC4(session key) 解密主体；
4. 校验块内校验 + FwuTail 的 `fwu_checksum`/`fwutail_checksum`。

**关键**：ECIES 的公钥在块 A、私钥在块 B，文件自身自带一对密钥，设备只验证两者自洽，
**不需要任何厂商私钥**。所以我们可以生成自己的 EC 密钥对 + 自己的 RC4 session key
来加密任意内层镜像，得到设备能接受的 `UPGRADE.HEX`。

## 4. 内层镜像

解密后的内层魔数是 `FWIMAGE FW `（11 字节，位于 `FWUPDATE.AP` `0x5000`），
后面紧跟 `FLASH_IDBIN` 目标标识（`0x500C`）。ATJ2157 的内层结构跟 Rockbox 记录的
ATJ2137 AFI 不同（AFI 魔数是 `AFI\0`、126 项的目录表），需要从
`FWUPDATE.AP` 的解析代码里还原——这是下一步。

## 5. 下一步（写路径）

1. **实现 `fwu_tool.py`**：FWU v3 解码/编码（自带 EC 密钥对生成 + RC4 + 表提取），先做
   「编码 → 自己解码」round-trip 自测。
2. **解 `FWIMAGE FW ` 内层结构**：反汇编 `FWUPDATE.AP` 中引用 `0x5000/0x500C` 的代码，
   还原表项格式与目标地址字段。
3. **构造第一份真机可试的 `UPGRADE.HEX`**：内容为「原样 LFI + 一个无改动的修改标记」，
   先验证设备接受容器、校验通过、**不改变任何数据**（可回滚），再谈真实修改。
4. 全程保留原始 NAND 备份（见 docs/19）作为回滚路径。

> 版权说明：格式事实来自 Rockbox 的 GPL 文档；`fwu_tool.py` 由我们独立实现，
> 厂商表数据来自本机固件提取，仅在本地使用，不进入 MIT 公开仓库。
