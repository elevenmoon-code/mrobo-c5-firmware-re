# 13 · CONFIG.BIN 编译格式与安全改法

`CONFIG.TXT` 是人读的配置源，`CONFIG.BIN` 是编译产物。**改默认设置必须动后者**。
本轮把格式解出来了，并写了 `tools/config_tool.py` 支持读取/修改/回写。

## 1. 容器格式

```
0x000  char[4]  "cfg\0"
0x004  ...      保留（本机为 0）
0x010  索引表：{u32 数据偏移, u32 数据长度}，8 字节一条
       条目数 = (首条数据偏移 - 0x10) / 8
       本机：首条偏移 0x4B0 → 共 148 条；表 0x010–0x4B0
0x4B0  数据区（各条目按长度切片）
0x72C+ 附加区：BT 名称（GB30 编码 "us215a蓝牙发射机" @0x8C4）等
```

## 2. 三种取值编码

| 类型 | 长度 | 结构 | 例子 |
| --- | --- | --- | --- |
| **range** | 8 | `{u16 默认值, u16 最小, u16 最大, u16 步长}` | `SETTING_AP_ID_LIGHTNESS` = `09 00 01 00 0B 00 01 00` → 9，范围 1–11，步长 1 |
| **enum / 数组** | 4+2n | `{u16 默认值, u16 选项数 n, u16 选项[n]}` | `MAINMENU_AP_ID_ARRAY` = `00 00 09 00 [00 00 07 00 …]` → 9 项 `[0,7,2,3,4,5,8,11,10]` |
| **string** | 变长 | NUL 结尾 ASCII | `USB_VID` = `"0x10D6\0"`；`INF_INQUIRY_INFORMATION_FOB` = `"ACTIONS USB DISK FOB 2.00\0"` |
| unset | 0 | 长度 0，值走编译期默认 | 148 条中有 83 条未持久化 |

这些编码能与 `CONFIG.TXT` 的 `KEY = 默认值[范围,步长]` 语法逐项对上，例如：

```
CONFIG.TXT: SETTING_AP_ID_LIGHTNESS = 9[1~11,1];
CONFIG.BIN: 09 00 01 00 0B 00 01 00   → value=9,min=1,max=11,step=1   ✓
```

## 3. 键序与映射

- `CONFIG.TXT` 的键顺序 = `CONFIG.BIN` 索引顺序（**第 53 条正好是 USB_VID = "0x10D6"**，与实机
  SCSI 描述符一致，交叉验证通过）。
- 132 个 TXT 键中，65 个有持久化值，其余 83 个长度为 0（编译期常量/未启用）。
- 148 条索引里多出的 16 条来自 `CONFIG.SPC` 的补充定义（本机未存储）。

## 4. 安全改法（已验证）

```bash
# 读出并定位
python tools/config_tool.py <unpacked> --json config.json

# 改默认语言为 2、亮度为 5，写回新文件
python tools/config_tool.py <unpacked> \
  --set SETTING_AP_ID_LANGUAGE_ID=2 \
  --set SETTING_AP_ID_LIGHTNESS=5 \
  --out CONFIG.BIN.new
```

回读验证（已实测）：

```
[2]  SETTING_AP_ID_LIGHTNESS = {range: value=5, min=1, max=11, step=1}
[10] SETTING_AP_ID_LANGUAGE_ID = {range: value=2, min=0, max=23, step=1}
changed entries: [2, 10]     ← 只有目标两项变化，其余 146 项逐字节不变
```

**约束：**
1. **range/enum 改法只动值，长度不变**，最安全。
2. string 条目必须 `新串长度 +1 ≤ 槽位长度`，否则要重建整张索引与数据区（工具会拒绝）。
3. 改完必须重算 `CONFIG.BIN` 在 LFI 目录里的文件校验和（sum32）与 LFI 头/目录校验和，
   否则升级流程会判定镜像非法。重打包工具下一步做。

## 5. 对修改工程的意义

- **默认语言、亮度、音量上限、桌面 AP 顺序、EQ、录音参数、USB 描述符**这些都能只改 `CONFIG.BIN` 完成。
- **蓝牙名**在 `CONFIG.BIN` 附加区（0x8C4，GB18030），与 `CONFIG.TXT` 的
  `BTSTACK_DEVICE_NAME = "us215a蓝牙发射机"` 对应；等长替换最省事。
- 与 STY 改法（图标/文案）互不干扰：一个是数据文件，一个是配置二进制。

## 6. 工具

| 工具 | 说明 |
| --- | --- |
| `tools/config_tool.py` | 解析 CONFIG.BIN、按索引/键名打印、`--set KEY=VAL` 打补丁、`--out` 写出 |

本地产物：`analysis/config-bin.json`（148 条完整解析）、`analysis/CONFIG.BIN.patched`（回读验证样本）。
