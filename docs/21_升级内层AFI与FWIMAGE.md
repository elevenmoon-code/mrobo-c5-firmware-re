# 21 · 升级文件内层结构：AFI 目录 + FWIMAGE(=LFI)

FWU v3 外层解开后是什么，这一轮搞清了。关键结论：**内层是 AFI 目录，条目里
`FWIMAGE.FW` 就是我们熟悉的 LFI 镜像，另有 `FLASH_ID.BIN` 和 BREC 条目。**

## 1. 来源

- 格式说明与工具实现来自 [nfd/atj2127decrypt](https://github.com/nfd/atj2127decrypt)：
  `decrypt/decrypt.c`、`decrypt/extract_fwimage.c`、`include/ucos-structs.h`。以下为事实摘要，
  本工程后续实现独立编写。

## 2. 目录项结构（`AFI_DIR_t`，32 字节）

```c
typedef struct {
    uint8_t  name[11];   /* 8.3 名字，空格填充 */
    uint8_t  type;       /* 'A','B','H','F','S','U','I' */
    uint32_t address;    /* 目标地址 */
    uint32_t offset;     /* 加密目录：字节偏移；FWIMAGE：512 字节扇区号 */
    uint32_t length;     /* 字节长度（向上取整到 512） */
    uint32_t sub_type;
    uint32_t checksum;
} AFI_DIR_t;
```

- 解密后的缓冲区**开头就是目录**（没有额外头部），遇到 `name[0]==0` 结束。
- **第一条目是签名/占位**，不是文件（nfd 工具从第 1 条开始处理）。
- 每个文件内容 = 原加密文件 `firmware_base + offset` 处的 `length` 字节，逐个解密。
- `firmware_base = DECRYPT_INOUT_LENGTH - InOutLen`（18432 - 实际头部长度），
  注释称"总是 0x800"。

## 3. 关键条目名（与 FWUPDATE.AP 里的字符串完全一致）

| 名称（11 字节 8.3 形式） | 实际文件 | 内容 |
| --- | --- | --- |
| `FWIMAGE FW ` | `FWIMAGE.FW` | **LFI 固件镜像**（magic `55 AA F0 0F`，目录在 0x200） |
| `FLASH_IDBIN` | `FLASH_ID.BIN` | Flash ID / 参数 |
| `BREC` + flash 类型（如 `BRECXXXX`） | BREC | 预合并镜像的 boot record（可选） |

## 4. FWIMAGE 容器 = LFI

`extract_fwimage.c` 里的结构定义：

```c
struct fwimage_header {
    uint8_t signature[4];      /* 0x55 0xAA 0xF0 0x0F */
    uint8_t version_string[12];
    uint8_t unknown[4];
};
```

- 目录位置 `FW_CENTRAL_DIRECTORY_OFFSET = 0x200`，条目就是上面的 `AFI_DIR_t`；
- 条目 `offset` 单位是 **512 字节扇区**，`length` 是字节长度；
- **这就是我们设备上的 LFI 格式**（签名 0x0FF0AA55、版本串 "1.101.56"、目录 @0x200、
  32 字节目录项、偏移按扇区）——两边完全对上。

## 5. 对我们设备（ATJ2157）的推论

ATJ2157 的升级链：

```
UPGRADE.HEX（FWU v3 加密）
  └─ FWDEC.AL 解密 → AFI 目录（明文）
       ├─ "FWIMAGE FW " → LFI 镜像（我们已有的 133 文件容器）
       ├─ "FLASH_IDBIN" → flash 参数
       └─ 可选 BREC 条目
```

- `FWUPDATE.AP` 里出现的 `FWIMAGE FW `、`FLASH_IDBIN`、`FWDec.al`、`UPGRADE HEX`
  正好是这条链的每一环，交叉验证成立。
- 造可刷镜像需要三样东西：
  1. **AFI 目录构建器**（条目 + 校验和）；
  2. **FWU v3 加密器**（块 A/B 混淆的逆运算 + EC 密钥对 + RC4 session key）；
  3. 正确的 `FLASH_ID.BIN`/地址字段（可以从现有 LFI 结构反推，或先不带 BREC 试纯 FWIMAGE）。

## 6. 当前卡点与下一步

- **ATJ2127 样本（Clip Sport）的密钥体系与本机不同**：用 Rockbox 的 ATJ213x 表能通过
  FWU 块 A/B 的校验和，但 `pub != priv*G`（EC 关系不成立），说明该样本走了另一条
  密钥/曲线变体；因此它只能用来验证容器结构，不能直接复用其密钥。
- 本机 `FWDEC.AL` 的数据段带的是 **Rockbox 公开的 ATJ213x 那套表**
  （`g_decode_A_table`/`sect233k1_G_x`/`g_decode_B_table` 逐字节一致），
  所以 ATJ2157 走的是 ATJ213x 风格 FWU v3：**自带自洽 EC 密钥对即可加密**。
- 下一步实现顺序：
  1. `fwu_encrypt.py`：生成 EC 密钥对（sect233k1）→ 构造块 A/B（解码的逆运算）+
     sector0 + ECIES + RC4 → 生成 FWU v3 文件；先做**自解密 round-trip 自测**；
  2. `afi_build.py`：把现有 LFI 包成 AFI 目录（`FWIMAGE.FW` + `FLASH_ID.BIN`）→ 套 FWU 外层；
  3. 生成**零改动** UPGRADE.HEX，先只验证设备能识别/解密/拒绝或接受，再谈真正改写。

## 7. 风险与回滚

- 现有完整 NAND 原始备份（docs/19，70.0 MiB，双副本可重建）是回滚底线。
- 设备自己的升级流程会校验 FWU 头/尾/块校验和、AFI 条目校验和、LFI 校验和；
  任何一步不过都应中止写入——所以第一份测试包设计成"内容与原厂一致"，最坏结果是不升级。
