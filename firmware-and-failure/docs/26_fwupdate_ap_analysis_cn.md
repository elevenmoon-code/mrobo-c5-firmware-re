# 26 · 设备自带升级程序 FWUPDATE.AP 分析（新路线）

> 2026-12-05。写入路径一直卡在「ADFU 下没有 NAND.DRV 运行期环境」。
> 换思路：用设备**自己的升级程序**完成写入，不碰 ADFU 的裸 program。

## 1. 发现

从设备 LFI 解包目录（`atj2157-build/fw_unpacked/`，133 个文件）里发现：

| 文件 | 大小 | 作用推断 |
|---|---|---|
| `FWUPDATE.AP` | 68,608 B | **升级程序模块**（设备内置，UI + 升级流程） |
| `FWDEC.AL` | 11,264 B | 固件镜像解密库（FWDec） |
| `UPGRADE.STY` | 76,800 B | 升级界面样式（UI） |
| `COMMON.STY` | 3,766,272 B | 公共 UI 资源 |
| `NAND.DRV` | 111,616 B | NAND 驱动（写流程已逆向，见 docs/25） |

`FWUPDATE.AP` 内可见字符串（ASCII）：

```
bt_f_upg, reboot_con, upgrade.sty, common.sty, aud_dev.drv, FWDec.al,
nand.drv, card.drv, uhost.drv, BTUPG   HEX, BT_FW_BUFF, reback_event,
exit_UPGD, WAIT REBOOT, BTUPG.HEX, module_type,
UPGRADE HEX, FWIMAGE FW , FLASH_IDBIN, CARDBREC
```

说明它做的事：加载 `upgrade.sty`/`common.sty` 显示升级界面 → 从外部介质（U 盘/TF 卡，`uhost.drv`/`card.drv`）读升级镜像（`FWIMAGE`/`UPGRADE HEX`/`BTUPG.HEX`/`FLASH_IDBIN`）→ 用 `FWDec.al` 解密 → 调 `nand.drv` 写 Flash → `reboot_con` 重启。

## 2. 模块结构

- 头部 0x0000-0x27FF：模块头 + 数据/字符串/指针表
- 代码区：从约 **0x2800** 开始（`push.w` 指令 57 处，首处 0x28E0）
- 字符串位于 0x3A48 起（`upgrade.sty`@0x3A48、`common.sty`@0x3A54、`FWDec.al`@0x3DD8、`nand.drv`@0x3E2E、`FWIMAGE`@0x5000）
- 代码通过 PC 相对/字面量池引用这些字符串

## 3. 为什么这条路线有戏

- 升级程序运行在**正常模式内核环境**里：`nand.drv` 已加载、运行期数据段（`0x2036F8`/`0x2037C0` 等）都已初始化
- 它调用的是厂商自己的写 Flash 例程——比我们裸调 ADFU 稳得多
- 我们已经有设备完整 LFI 与全部模块，可以离线把 FWUPDATE.AP 的逻辑逆出来，确定它期待的文件名、格式、校验方式
- 一旦格式对上，就能把「改过蓝牙名的 LFI 镜像」打包成它认识的升级镜像，让设备自己写进去

## 4. 下一步（离线，不碰设备）

1. 反汇编 0x2800 起的代码，定位入口与主流程
2. 找到字符串引用点（`FWIMAGE`/`UPGRADE HEX`/`BTUPG.HEX`/`FLASH_IDBIN`），确定它读哪个文件、从哪里读（U 盘根目录/卡根目录/内部）
3. 逆 `FWDec.al` 的解密调用约定（密钥/头部格式）
4. 对照我们已有的 ATJ2127 格式升级包（`analysis/UPGRADE_v_*.bin`），判断设备到底认哪种格式
5. 生成最小测试镜像（只改一个字节的 LFI 头），通过升级流程写入并回读验证

## 5. 当前设备状态

- 设备已回到正常模式（`10d6:1101`），可正常使用
- ADFU 写路径实验暂停，避免再把 bridge 搞挂
