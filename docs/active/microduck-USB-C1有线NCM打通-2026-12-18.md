# MicroDuck USB-C1 有线（NCM）打通 — 2026-12-18

> 一手证据：`.workbuddy/evidence/usb-ncm-wired-20261218.json`。本轮只打通有线链路，**未重启、未改
> `/boot/extlinux.conf`、未加 overlay**；`ship_verdict=NOT_SHIPPABLE` 不变。

## 1. 结论（先读）

板 = Radxa ZERO 3W，**没有板载 RJ45**（`end1` 是物理未引出的幽灵 GMAC）。有线 = **USB-C1（USB2.0 OTG，
也是供电口）做 USB 网卡 NCM**。用户现场确认数据线已插、绿灯常亮，但此前 Windows 侧枚举不到设备。

**根因不是线/口，也不是 dr_mode**：板上 `dr_mode=otg` 本来就是对的；真正缺的是**板端从未创建 NCM
gadget function 并绑定 UDC**。按 Radxa 官方 `radxa-otgutils` 的 configfs 序列建 `ncm.usb0` 并
`echo fcc00000.usb > UDC` 后，UDC 立刻从 `not attached` 变 `configured`，Windows 随即枚举出网卡。

**已达成**：Windows `10.42.0.1` ⇄ 板 `usb0 10.42.0.100`，SSH over USB 真 banner + 登录成功，
主机指纹与板锚逐字一致（无中间人），且已做开机自启持久化。

## 2. 一手依据（查证日期 2026-12-18）

| 来源 | 关键事实 |
|---|---|
| Radxa USB Networking 文档 `docs.radxa.com/en/zero/zero/radxa-os/usbnet` | OTG 口插线 → Peripheral overlay → 开 `radxa-ncm@*.*`；主机 `enx*`=10.42.0.1/24、设备 `usb0`=10.42.0.x |
| ZERO 3W 硬件接口 `docs.radxa.com/en/zero/zero3/hardware-design/hardware-interface` | USB-C1=USB2.0 OTG（供电+外设），USB-C2=USB3.0 HOST（纯主机）；无 RJ45 |
| `github.com/radxa-pkg/radxa-otgutils` `src/radxa-otgutils`（main） | NCM gadget = `modprobe libcomposite` → `usb_gadget/$UDC`（VID=0x1d6b, PID=0x0104）→ `functions/ncm.usb0` → config 软链 → `echo $UDC > UDC` |

## 3. 落地步骤（本次真实执行）

1. **只读诊断**：`.workbuddy/scripts/microduck-ble-provision/md_wired_probe.py`（UDC/gadget/overlay/NM），
   `md_ssh_exec.py`（通用只读 SSH 执行器，口令从凭据文件读入内存不进 argv）。
   - 查得 `dr_mode=otg`（无需改 overlay）、`configfs` 已挂载、`CONFIG_USB_CONFIGFS_NCM=y`（内核支持）、
     `/sys/class/udc/fcc00000.usb` 存在、`/sys/kernel/config/usb_gadget` 为空。
2. **建 NCM gadget（内存态）**：`.workbuddy/scripts/microduck-ble-provision/md_wired_ncm.sh <UDC> setup`，
   逐字复刻官方 configfs 序列，VID/PID 用官方 `0x1d6b/0x0104`。
   - 结果：`udc_state=configured`、`current_speed=high-speed`、板侧出现 `usb0`。
3. **配 IP**：板 `usb0` = `10.42.0.100/24` UP；Windows `UsbNcm Host Device`（以太网2, ifIndex 53）= `10.42.0.1/24`。
4. **持久化**：`/usr/local/bin/md-wired-ncm` + `/etc/systemd/system/md-usb-ncm.service`（oneshot,
   `enable`+`active`）+ NM 连接 `md-usb0`（usb0 静态 IP, autoconnect）。主机侧 IP 为 Manual（持久）。
5. **未做**：未重启（留用户现场决定）、未改 extlinux.conf / overlay、未加 radxa-ncm 官方包（用等价 configfs 实现）。

## 4. 验证（一手读数）

- Windows 枚举：`USB\VID_1D6B&PID_0104` → `UsbNcm Host Device`（`以太网2`, ifIndex 53, Status=Up）。
- `ping 10.42.0.100`：TTL=64，约 1–2ms（WiFi 路径约 55ms）。
- `10.42.0.100:22` → `SSH-2.0-OpenSSH_10.0p2 Debian-7`；paramiko 登录成功，`hostname=microduck`。
- 主机指纹：`SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s`，USB 与 WiFi 两路逐字一致 = 板锚。
- service：`enabled` + `active`；gadget `configured`、`functions=[ncm.usb0]`。
- `Test-NetConnection 10.42.0.100:22` → `TcpTestSucceeded=True`。

## 5. 回滚（完整可逆）

```bash
# 板侧（SSH 任一路径）
sudo systemctl disable --now md-usb-ncm.service
sudo nmcli con delete md-usb0
sudo bash /usr/local/bin/md-wired-ncm fcc00000.usb rollback
# 主机侧（管理员 PowerShell）
Remove-NetIPAddress -InterfaceIndex 53 -IPAddress 10.42.0.1
```

未改 `/boot/extlinux.conf`、未加 overlay、`dr_mode=otg` 原值未动，回滚后即回到纯 WiFi/SSH 状态。

## 6. 边界 / 待现场

- 持久化服务的**开机自启效果未验证**（本轮未重启）；下次重启后确认 `以太网2` 自动 Up 且能 ping 10.42.0.100。
- USB-C1 兼供电口：换非数据线或改插 USB-C2（HOST）不会枚举。
- 板→主机方向 ICMP 100% 丢（疑 Windows 入站防火墙），未深究；主机→板 SSH/ICMP 均通，不影响主目标。
- 凭据（SSH 口令 / BLE PIN / WiFi 密码）全程未落盘、未进日志/文档。
- Kotlin/App 侧同类问题按用户指示**往后放**，本轮未动。

## 7. 本地一手资料交叉核对（同词不同物澄清）

- 本地 `microduck-software/.upstream/replica/tools/radxa/README.md:36`、`release-notes-20260920.md:32,83`
  提到 `dwc3-peripheral` overlay + `g_serial` + `serial-getty@ttyGS0`：那是 **fanhao replica 定制镜像**，
  用途是把 OTG 口当 **USB 串口（COM 口 115200）**登录，**不是 NCM 网卡**，也不是本次板上的 Radxa OS 原版。
  二者都动 USB-C1/OTG，但 function 不同（g_serial vs ncm.usb0）、镜像不同 ⇒ **不构成冲突，也不可互相套用**。
- 同批 replica 资料明确"连接板载 USB 应插 `5V IN / USB_OTG`（USB2.0）口，另一个 USB3.0 Host 口不是"，
  与本次 ZERO 3W 硬件接口一手结论（USB-C1=OTG、USB-C2=HOST）**一致**，反向印证口位判断。
- `docs/active/microduck-换网络环境重配网机制与操作-2026-12-18.md` 第 3 节"USB-C 直插电脑不是配网通道"
  写于本轮打通**之前**（当时 gadget 未配、仅推测 ADB）⇒ 已被本轮实测翻案：配好 `ncm.usb0` 后 USB-C1
  可出网卡 + SSH，详见本文。
