# MicroDuck / Radxa ZERO 3W 换网络环境重配网机制与操作

_2026-12-18。一手来源：kissqy 固件 `microduck_wifi_r7.py`（社区快照 v340，REVISION `R10-boot-only`）、Radxa 官方硬件文档（docs.radxa.com/en/zero/zero3，查证 2026-12-18）、本地 11-14 主板验收文档。本文只讲机制与操作口径，不改板、不臆断当前状态。_

## 0. 背景与问题

2026-12-18 用户把板从原网络（连"我家的 WiFi"、`192.168.50.216`）带到实验室网段（`192.168.1.209/24`），USB-C 直插电脑、绿灯常亮但 USB 零枚举、SSH 不通。用户问"换网络环境连不上 WiFi 能不能修/怎么调整"。

**关键诚实前提**：截至本文写作，板子是否 boot 成功仍 `UNVERIFIED`（绿灯常亮只证明 5V 供电，瑞莎官方明确"绿灯 ≠ 启动成功"）。本文讲的是"换网络环境后如何重新配网"的**机制**，不是断言板当前就卡在这一步。USB 零枚举有 3 种可能（纯充电线 / 板未 boot / 固件未开 adb gadget），主机侧无法区分（详见当日日志 10:14 条）。

## 1. 板上 WiFi 启动机制（源码级一手）

`microduck_wifi_r7.py` 的 `WifiStartup.run_boot()`（`microduck_wifi_r7.py:198-217`）逻辑：

```
开机 → wait_wireless() 等无线网卡就绪
     → wait_for_saved_wifi()（SAVED_WIFI_SECONDS=60s）
         → 遍历已保存 WiFi profile（nmcli connection show，过滤 infrastructure 模式）
         → 逐个 nmcli connection up uuid <id>，每个最多 20s，总预算 60s
         → 连上任一已保存 WiFi ⇒ home_ready()=True ⇒ "已连上 Wi-Fi"，开机检查结束
     → 60s 内一个都连不上 ⇒ show_hotspot_with_captive()
         → 开启 AP 热点（SSID=Microduck-kissqy，网关 10.42.0.1/24，密码默认 12345678）
         → serve_portal() 启动配网页（首次配置入口）
```

关键常量（`microduck_wifi_r7.py:14-20`）：`READY_SECONDS=60`、`SAVED_WIFI_SECONDS=60`、`AP_ATTEMPTS=3`。AP profile 固定在 `/etc/NetworkManager/system-connections/Microduck-Setup.nmconnection`（`/etc/...`，非 `/var/lib/...` —— 11-14 文档曾因无权限未核实 provisioned 路径，本文以源码为准）。

**⚠️ 重大边界（源码 docstring 明写）**：
> "Only initial startup retries. Once Wi-Fi or the AP is ready, there is no runtime recovery, decision file or automatic restart."

即：**只在开机阶段重试一次；运行中 WiFi 掉了不会自动重连、不会自动重开热点**。所以"换网络环境"的传播不是运行时自愈的——必须让板子经历一次开机检查（`run_boot`），才会重新走"连已存 WiFi → 失败则开 AP"的流程。

## 2. 换网络环境的三种调整方式（按推荐度）

### 方式 A：让板开机重走配网流程 → AP 热点重新配网（推荐，无需串口）

1. 确保板子**重新上电/重启**，触发 `run_boot()`。
2. 若板当前所在环境没有任何它保存过的 WiFi，60s 后会开 AP 热点 `Microduck-kissqy`。
3. 手机/电脑连这个热点（密码默认 `12345678`，除非改过），访问 `http://10.42.0.1:8088/`（11-14 文档记 `:8088` 为配网页端口，但当时 AP 已关闭未能实测；端口以现场为准）。
4. 在配网页提交实验室 WiFi 的 SSID/密码 → 板连上新网络 → 拿到实验室网段 IP → 从电脑 SSH 过去。

**注意**：这是"破坏性/需现场"操作——要能让板重启、要有第二台设备连热点、要知道实验室 WiFi 的 SSID/密码。且 11-14 文档明确 `:8088` 首启配网页当时未验证（`UNVERIFIED`），不保证一次成功。

### 方式 B：串口 console 直接改 NetworkManager 连接（最可靠，但要 USB转TTL 模块）

板的调试串口是 **GPIO Pin8(TX)/Pin10(RX) 的 UART2_M0 @ 1500000 8N1**（Radxa 官方硬件文档），是 40pin 排针上的 TTL 电平，**不是 USB 口**。需要：

1. 一个 USB 转 TTL 模块（CH340/CH343/CP210x 均可），接板 GPIO Pin8/10 + GND，波特率设 **1500000**。
2. 电脑上出现 COM 口（真设备，非 COM3 幽灵残留），串口工具登录板 console。
3. 登录后直接用 nmcli 改 WiFi：
   - 扫描：`nmcli device wifi list`
   - 连接：`nmcli device wifi connect "<SSID>" password "<密码>" ifname wlan0`
   - 或改已存 profile：`nmcli connection modify <id> 802-11-wireless.ssid "<SSID>" wifi-password "<密码>"`
4. 板连上实验室 WiFi 拿 IP，再从电脑 SSH。

官方警告：UART2_M0 同时是 U-Boot 控制台，若作为普通串口且输入会中断启动。仅用于登录后操作、不在启动时乱按键即可。

### 方式 C：离线改 TF 卡里的 WiFi profile（不开机、不用串口）

1. 取出板的 microSD 卡，插电脑读卡器。
2. 编辑 `/etc/NetworkManager/system-connections/` 下的 WiFi profile（`.nmconnection`），改 `802-11-wireless.ssid` 与 `wifi-security.psk`。
3. 卡插回板，开机 → `wait_for_saved_wifi()` 会连上新 WiFi。

**注意**：这需要知道 profile 文件名和内容结构；且改错了会破坏启动网络。**当前未验证板的 TF 卡是否可这样改**，标 `UNVERIFIED`。

## 3. 与 USB-C 直连的关系（澄清误区）

- USB-C 直插电脑**不是**配网通道。ZERO 3W 的 USB-C1 是 OTG+供电，只有板上 `adbd` 服务在跑才会枚举 ADB；USB-C2 是纯 HOST，插电脑不会出现任何设备。
  - **2026-12-18 当日晚些时候已翻案（USB-C1 可作有线网卡）**：在板上用 configfs 建 `ncm.usb0` gadget 绑定 UDC 后，USB-C1 枚举为 NCM 网卡（`10.42.0.100 ⇄ 10.42.0.1`），SSH over USB 打通，无需改 overlay/重启。此前"只能靠 adbd 枚举 ADB"的说法只在 ADB 语境成立，不代表 USB-C1 不能出网。详见 `docs/active/microduck-USB-C1有线NCM打通-2026-12-18.md`。
- 调试串口在 GPIO 排针，不在 USB-C 口。
- 所以"USB-C 连电脑"既不能配 WiFi、也不能出串口（除非 adbd/gadget 配好），**换网络环境的正解是走上面 A/B/C 三种方式**，不是折腾 USB-C。

## 4. 当前未闭环项（诚实）

- 板是否 boot 成功：`UNVERIFIED`（绿灯常亮不足以判定）
- 板的 kissqy 固件是否含本文所述 R10 WiFi 脚本：`UNVERIFIED`（源码来自社区 v340 快照，板上 v60 固件的 WiFi 组件版本未逐文件核对；但 11-14 实测板确实开过 `Microduck-kissqy` 热点 + `:8088` 配网页，行为与 R10 一致）
- 实验室 WiFi 的 SSID/密码：用户未告知，方式 A/B 都需要
- 配网页 `:8088` 实际可用性：`UNVERIFIED`（11-14 未实测）
- USB 零枚举三因（充电线/未 boot/未开 gadget）：主机侧无法区分，需现场动作 A/B 才能定

## 5. 决策建议

1. **先确认板 boot 没**：能接 HDMI 显示器看 login prompt 最快；或有 USB转TTL 模块接 GPIO Pin8/10 看 U-Boot→内核→login。
2. **若 boot 正常但连不上实验室 WiFi**：方式 A（重启 → 连热点 → 配网页）最省事，需实验室 WiFi 凭据。
3. **若要最可靠、可脚本化**：方式 B（串口 console + nmcli），顺带能核验板上各项 sha、做软件部署。
4. **全程红线**：物理动作（站立/HOME/0x0B/上力/舵机写）一律等有身体 + 用户独立拍板；本文只涉及网络配置，零 intent、零 torque。`ship_verdict=NOT_SHIPPABLE` 不变。
