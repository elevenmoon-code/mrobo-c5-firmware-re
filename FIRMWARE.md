# 为什么固件本体不随仓库分发

## 一句话

固件不是本项目作者的版权物，**任何开源协议（GPL、MIT、Apache 都一样）都授权不了它**。能开源的是工具、文档和分析结果；固件本体只能留给你自己在设备上提取。

## 证据

解包后的固件里有一份 `LEGAL.TXT`：

```
Copyright (c) 2013 Actions Semiconductor Co., Ltd. All rights reserved.
```

“All rights reserved” = 未授予任何再分发许可。

此外固件还包含多类第三方权利内容：

| 内容 | 例子 | 风险 |
| --- | --- | --- |
| 编解码器 | `ADWMA.AL`、`ADAAC.AL`、`ADMP3.AL`、`ADAPE.AL` | 编解码器有专利与授权约束 |
| 蓝牙协议栈 | `BT.AP` / `BTENGINE.AP`（Beken 平台协作） | 厂商专有实现 |
| 界面美术资源 | `.STY` 内的图标、开机画面 | 厂商美术版权 |
| 字体与码表 | `UNICODE.FON`、`V874.TBL` 等 | 字体通常单独授权 |
| 字典 | `DATA.DIC`、`VHEAD.DIC` | 可能有数据授权 |

即使固件是你花钱买的硬件的一部分，**买到的是使用设备的权利，不是复制和再分发固件的版权**。

## 把固件传到 GitHub 会发生什么

1. 版权方（或代表其的自动化系统）发 DMCA takedown，仓库被下架、账号可能收到 strike；
2. 含编解码器/字体的二进制可能触发更多投诉；
3. 一旦被记录，后续账号风险由提交者承担。

这不值得。

## 那“逆向参考”怎么解决

本仓库提供的是**可复现性**，不是二进制：

1. **提取工具**：任何人拿自己的一台 mrobo C5，按 `docs/05_实机固件提取完全指南.md` 就能得到同一份固件。
2. **哈希清单**：`manifests/` 里有完整的 SHA-256。你提取出来的文件对不对，一比就知道。
3. **结构文档**：LFI、yqhx、RU3 `.STY`、`.LIB` 的格式都写清楚了，不依赖特定二进制也能理解。
4. **参考固件引用**：本项目分析时用到的 SanDisk Clip Sport 官方包、Actions US212A SDK demo，只记录来源 URL 与 SHA-256，不随仓库分发。
5. **补丁而不是整包**：如果将来要做功能修改，正确的分享形式是**只含原创改动的补丁/脚本**，让使用者对自己的设备应用，而不是分发改过的整包固件。

## 已验证的产物哈希（用于比对，不含内容）

| 产物 | 字节 | SHA-256 |
| --- | --- | --- |
| `lfi_raw.bin`（NAND 双副本） | 50,331,648 | `991b13a3c9b170790882531f3f7a5dd7ae4bfb07e7f1308d1e21d7b16ea170d6` |
| `lfi_repaired.bin`（修复后） | 24,817,664 | `3f37e29aabb5f54017fcc8527da29faf02752327af6e8c2650010840aede5408` |
| `mbrec0.bin` | 1,024 | `ea9c1e767e2eca8f87fdb725a1a8f6ef32e310188b57a3eece1de639a2a7f22c` |
| `brec0.bin` | 88,576 | `17f625672e1ec968c30b7c8b6a612fceac9b048d00cb1f4f13cf81f11ae39c80` |
| `rom-00000000-256k.bin` | 262,144 | 见 `manifests/extraction-summary.json` |
| `sram-00100000-128k.bin` | 131,072 | 见 `manifests/extraction-summary.json` |

如果你自己提取的结果与上面的哈希一致，说明设备批次/固件版本与本项目一致。

## 如果你需要把固件给自己或协作者

- 私有存储、加密压缩包、离线交付；
- 不要放公开 Git 仓库，不要放公开网盘链接；
- 如果做协作研究，用「补丁 + 复现脚本」的方式，而不是整体固件。

---

*本文件只解释取舍，不构成法律意见。*

---

## 2026-12-06 更新

原“不含固件本体”的约定已被机主解除：固件转储与失败升级包已发布到
[`firmware-and-failure/`](firmware-and-failure/)，并附带变砖事故说明
（[`FAILED_UPGRADE_WARNING.md`](firmware-and-failure/FAILED_UPGRADE_WARNING.md)）。
此前“公开风险”的担忧已由本次真实变砖事故坐实，读者请勿重蹈覆辙。
