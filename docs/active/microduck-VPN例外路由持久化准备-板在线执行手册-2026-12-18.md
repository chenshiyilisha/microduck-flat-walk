# VPN 例外路由持久化：板在线执行手册（2026-12-18）

> 状态：**准备完成，USB 路由待板在线执行**。板当前离线（NCM `Present=False`、10.42.0.100 全丢、WiFi 板不可达），本轮只做主机侧准备，零板操作。

## 1. 为什么板受影响、手机 adb 不受影响

同为 USB 线，但工作在协议栈不同层：

- **手机 adb over USB**：走 WinUSB bulk 端点（`AdbWriteEndpointSync`/`AdbReadEndpointSync`，AOSP `client/usb_windows.cpp`），数据以 USB 包直传，**不封装 IP、不查路由表**；client→server 的 `TCP 5037` 仅本机 loopback。VPN 只在 IP 层注入路由 ⇒ 够不到。
- **板子 USB NCM**：枚举成 `UsbNcm Host Device`（以太网2）虚拟网卡，板 `usb0`=`10.42.0.100`。SSH 包必须查 Windows 路由表。outline-tap0 注入 `10.0.0.0/8 → 2.0.1.4`，`.100` 落在 10 段 ⇒ 被最长前缀匹配送进隧道。

## 2. 一手依据（查证 2026-12-18）

- Microsoft Learn `New-NetRoute -PolicyStore`：**"By default, a route is saved in both stores. Use this parameter only when you need to create a route in just the ActiveStore."** ⇒ 旧脚本写死 `-PolicyStore ActiveStore` 就是"临时"根因；不加该参数即持久化，重启后从 PersistentStore 恢复到 ActiveStore。
- Microsoft Learn `route /p`：持久路由写入 `HKLM\...\PersistentRoutes`，TCP/IP 启动时初始化路由表。
- `NextHop 0.0.0.0` = on-link（本地子网），适用于 USB NCM 点对点链路。
- Windows 路由选择 = 最长前缀优先：`/32` > `/8`，故 `/32` 例外可绕过 VPN 劫持。

## 3. 交付脚本

`.workbuddy/scripts/microduck-ble-provision/md_vpn_bypass_route.ps1`

- 双模式：`-Mode Temp`（ActiveStore，重启失效）/ `-Mode Persistent`（双 store，默认，重启恢复）
- 双链路：`-Link USB`（目标 10.42.0.100，on-link，网卡动态发现）/ `-Link WIFI`（目标 192.168.1.254，via 192.168.1.1）
- 幂等、带 `-Rollback`（双 store 都清）、`-VerifyOnly`（只读）、`-Selftest`（离线 8/8）
- 网卡不在位时安全退出 rc=3，不写悬空路由

## 4. 板在线后执行（需管理员 PowerShell）

```powershell
$s = "E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/scripts/microduck-ble-provision/md_vpn_bypass_route.ps1"

# 0) 自检（离线可跑）
& $s -Selftest

# 1) 确认 USB NCM 网卡已枚举（插 USB-C1 数据线）
Get-PnpDevice -PresentOnly | Where-Object { $_.FriendlyName -like '*UsbNcm*' }

# 2) 加持久 /32 例外（一劳永逸；同时即时生效）
& $s -Link USB -Mode Persistent

# 3) 核验：两 store 都有 /32、实际出接口 = NCM 网卡（非 if21 tap0）
& $s -Link USB -VerifyOnly
ping 10.42.0.100
# SSH banner：应返回 SSH-2.0-OpenSSH_10.0p2 Debian-7
```

> 用户要的"临时 + 一劳永逸一起做"：Persistent 模式本身就是"立即写 ActiveStore 生效 + 写 PersistentStore 重生"二者合一，一条命令同时满足，无需先 Temp 再改。

## 5. 回滚

```powershell
& $s -Link USB -Rollback     # 删 10.42.0.100/32（ActiveStore + PersistentStore）
```

**本轮已顺带把 WiFi 板 `192.168.1.254/32` 从"仅临时"升级为持久**（实测双 store 均在、选路 if11）——这是授权的"一劳永逸"同批落地。如需还原为临时：`-Link WIFI -Rollback` 后 `-Link WIFI -Mode Temp`。

## 6. 诚实边界

- USB 持久路由**无法在网卡离线时预写**（Windows 按接口索引绑定，索引悬空）；板在线才绑定，这是固有行为非脚本缺陷。
- outline 每次重连仍重注入 `/8`，但 `/32` 更长前缀 + 双 store ⇒ 重连/重启后仍优先、自动恢复。
- 端到端有效性待板在线实测，本轮未验证，不冒充已通过。
- 全程零板操作；`ship_verdict=NOT_SHIPPABLE` 不变。
