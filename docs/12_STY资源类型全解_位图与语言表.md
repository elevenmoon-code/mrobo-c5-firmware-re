# 12 · STY 资源类型全解：位图 + 语言字符串表

上一版把大 STY 里「kind≠2」的记录当成表结构损坏，**错了**。逐记录独立校验后确认：

| kind | 含义 | 证据 |
| --- | --- | --- |
| **2** | RGB565 位图 | 长度 = 宽×高×2，已导出 1003 张不重复 PNG |
| **1** | **UTF-16LE 语言字符串表** | 载荷是 `{u32 offset, u32 size}` 连续索引，每个条目指向一条 NUL 结尾的 UTF-16LE 文本 |
| 0 | 空槽 | 记录全 0 |
| 其它（65535、6371 等） | 未解（可能是调色板/布局表） | 占比很小 |

`0` 与 `65535` 等「异常 kind」只是**另一种资源类型的正常记录**，并不是解析漂移——
记录总数与文件头 count 字段完全吻合（例如 COMMON：409 位图 + 28 字符串表 + 19 空 + 18 + 3 = 477）。

## 1. 字符串表格式（kind=1）

以 `SETTING.STY` 第 0 条记录为例：`off=0x5C0, size=0x231E`。载荷是连续的索引条目：

```
0x0005C0: 68 0E 00 00 | 24 00 00 00     → (offset=0x0E68, size=0x24)
0x0005C8: 8C 0E 00 00 | 14 00 00 00     → (0x0E8C, 0x14)
0x0005D0: A0 0E 00 00 | 0A 00 00 00     → (0x0EA0, 0x0A)
```

每个条目的 `offset + size` 正好等于下一条目的 `offset`（连续排布），被指向的字节是
**以 `\x00\x00` 结尾的 UTF-16LE 字符串**：

| 偏移 | 长度 | 文本 |
| --- | --- | --- |
| 0x0E68 | 0x24 | `Password Setting` |
| 0x0E8C | 0x14 | `10 Minut` |
| 0x0EA0 | 0x0A | `10` |

## 2. 各模块的语言表数量

| 模块 | 语言表数 | 每表字符串数 |
| --- | --- | --- |
| SETTING.STY | 28 | 271–272 |
| MUSIC.STY | 28 | 132 |
| COMMON.STY | 28 | 67–68 |
| MAINMENU.STY | 28 | 32 |
| TOOLS.STY | 28 | 215/189 |
| RECORD.STY | 28 | 94 |
| RADIO.STY | 28 | 57 |
| EBOOK.STY | 28 | 40 |
| BT.STY / WORKSTEP.STY | 28 | 34 |
| PICTURE.STY | 18 | 18 |
| VIDEO/BROWSER/PLAYLIST.STY | 11 | 11 |
| ALARM/UPGRADE.STY | 4 | 4 |
| UDISK.STY | 3 | 3 |
| CONFIG.STY | 2 | 2 |

**总计 27,638 条字符串**（18 个 STY 模块）。

## 3. 语言槽位识别（SETTING.STY 28 槽）

按字符脚本与关键词判定：

| 槽位 | 语言 | 判定 |
| --- | --- | --- |
| 19 | **简体中文** | `密码设置` |
| 20 | **繁體中文** | `密碼設置` |
| 21 | **日本語** | `パスワードの設定`（假名 596 字） |
| 22 | **한국어** | `CD 설치`（谚文 558 字） |
| 23 | **עברית（希伯来）** | `מתקין תקליטור` |
| 24 | **العربية（阿拉伯）** | `مثبّت القرص المضغوط` |
| 25 | **ไทย（泰）** | `CD ตัวติดตั้ง` |
| 1 | **Ελληνικά（希腊）** | `Εγκατάσταση`（希腊字母 1831） |
| 14 | **Русский（俄）** | `Установочный диск`（西里尔 1561） |
| 0 | Čeština（捷克） | `Instalátor CD`、`Nastavení dat` |
| 3 | Dansk（丹麦） | `Tænder du for equalizeren … Fortsæt` |
| 5 | Català（加泰） | `Temp. retroiluminació` |
| 6 | Français | `Prog. de rétroéclairage` |
| 7 | Italiano | `equalizz.`、`FullSound` |
| 8 | Magyar（匈牙利） | `Telepítő CD` |
| 10 | Norsk（挪威） | `Hvis du slår på eq. …` |
| 11 | Polski | `Czas podświetlenia` |
| 13 | Português | `Espaço livre:[%s]MB` |
| 15 | Slovenčina（斯洛伐克） | `Inštalačný program` |
| 16 | Suomi（芬兰） | `Vapaata tilaa:[%s]MB` |
| 17 | Svenska（瑞典） | `equalizern avaktiveras … Fortsätt` |
| 18 | Türkçe | `CD yükleyici` |
| 26 | Română | `Strălucire` |
| 2/4/9/12/27 | 待定（拉丁语系，可能与 0/3/… 重复或为英/德/荷等变体） | 关键词不足 |

槽位 19/20 与 `SETTING.INI` 的 `LANGUAGE CHI=19, TRI=20` 完全一致，交叉验证成立。

## 4. 对修改工程的意义

- **界面文案可以整套替换**：改 `kind=1` 表里任意一条 UTF-16LE 文本，重建索引条目（offset/size）即可，
  不需要动代码；字符串长度可以变，只要重算索引与 LFI 校验和。
- **语言/主题是数据驱动的**：没找到 `setgreen.sty` 这类文件，说明主题是同一 STY 内的位图变体
  （COMMON 有 351 张不重复图标）；语言则是同一 STY 内的 28 张字符串表。
- 位图与字符串分开存储，改图标（kind=2）和改文案（kind=1）互不影响，是**最安全的两种改法**。

## 5. 工具与产物

| 工具 | 用途 |
| --- | --- |
| `tools/sty_scan.py` | 逐槽位独立校验，导出全部可解位图（去重） |
| `tools/sty_strings.py` | 提取全部 kind=1 语言字符串表，输出 JSON + 每语言 .txt |

本地产物：
- `atj2157-build/ui_full/`：**1,003 张不重复 PNG**
- `atj2157-build/ui_strings/<模块>/lang_NN.txt`：**27,638 条字符串**
- `analysis/sty-scan.json`、`analysis/sty-strings.json`、`analysis/sty-languages.json`

> 注意：界面位图与文案是厂商版权物，**只保留在本地交付包，不进入公开仓库**；
> 公开仓库只放解析工具与格式文档。
