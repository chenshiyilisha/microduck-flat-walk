# 软件侧收口：配对 PIN 更换 + 扫码常驻守护（2026-12-04 21:40–21:47）

_用户「软件侧可做都做了」并经确认选择「把剩余软件改动都落地」。本轮两处写类板级改动 + 一处诚实 BLOCKED。全程保留回滚点；PIN 明文只在本会话回复中告知用户，不落证据/日志/文档/记忆。_

## 0. 一手依据（先查清才动手）

| 事项 | 一手结论 | 来源 |
|---|---|---|
| PIN 写路径 | `system.setPairingPin`，必须 6 位 ASCII 数字，前导零保留；PIN 不写 journal | `configd/src/store.rs:117-131`、`configd/src/main.rs:521-533` |
| 改 PIN 是否要重启 btd | **不需要**——agent 每次配对通过 unix socket 向 configd 实时取 PIN | `btd/src/pairing.rs` 的 `pin()` + 测试 `the_pin_is_fetched_over_the_socket` |
| PIN 不可走 BLE | PIN 读写方法在 btd 路由表中 upstream=None（unpaired peer 不得读/写） | `btd/src/route.rs:627-639` |
| 谁有权写 PIN | configd 实跑 `--allow-user btd`，`may_mutate` 只认 uid/主组 ⇒ 必须 btd 用户；root/nobody 应被拒 | `configd/src/main.rs:112-131` + 板侧实测 |
| 扫码常驻触发语义 | `arm()` 只在 BLOCKED/FAILED 且非退避时开放一次性窗口；已连/自愈中拒。不自动扫码是安全设计，不是缺功能 | `md_wifi_qr_state.py:148-162` |
| 防火墙 A1 | 板上**没有 iptables 也没有 ip6tables/nft** ⇒ 原方案 A1 工具缺失 | 板侧 `which`/执行实测 `soft-harden-recon.json` |

## 1. 配对 PIN：出厂默认 → 每机唯一

### 1.1 板上实证（证据 `pin-change.json`，已脱敏）
- 改前基线 `is_default=true`；脚本以此为前置，若不是默认值**直接 abort**，不覆盖用户已有 PIN。
- 以 `btd` 用户（uid 987）经 `/run/configd.sock` 写：`status=OK`。
- 回读验证：`is_default=false`、`matches_expected=true`、`pin_length=6` ⇒ `PIN_CHANGED`。
- 负对照：`nobody`（uid 65534）连 socket 即 `PermissionError` ⇒ 不能写。
- 判定器 `md_pin_judge.py` 8/8（含两处**明文 PIN 落盘守卫**：top-level 与 write response 的 pin 字段必须是 `<redacted:...>`，出现明文直接 `PIN_EVIDENCE_LEAK`）。证据重放 `PIN_CHANGE_VERIFIED`。
- 原始含明文临时证据读后**立即删除**；仓库中只留脱敏版。

### 1.2 回滚
以 btd 用户调 `system.setPairingPin {"pin":"000000"}` 即恢复出厂态（值未写入任何仓库文件）。

### 1.3 用户须知
新 PIN 已在会话回复中明确告知；请用它在 App/手机侧配对。`000000` 已失效。

## 2. 扫码常驻守护：显式触发，不自动扫

### 2.1 为什么这样做
`md_wifi_qr_run.py` 只有 `--status/--once/--scan-once`，状态机 `arm()` 明确要求「物理在场 + 显式授权」。硬做「自动循环扫码」会违背一手安全设计。因此落地为：
- `md_wifi_qr_daemon.py`：以 btd 用户常驻，维持 `Runner.start()/tick()` 状态机；监听 `/run/wifi-qr/scan.sock`（0600 owner btd），只接受精确字段 `{"cmd":"scan"}`，多余字段一律拒（对齐 `deny_unknown_fields` 纪律）；回包白名单，绝不携带密码。
- `md_wifi_qr_trigger.py`：显式触发 CLI，只发命令、不自己取帧/连接。

### 2.2 部署（可回滚）
- 脚本复制到 `/opt/robot/wifi-qr/`，owner `btd:robot`、mode 0750，旧文件备份 `.bak-20261204-214521`。
- 新增 `/etc/systemd/system/md-wifi-qr.service`（User=btd / Group=btd / SupplementaryGroups=robot / RuntimeDirectory=wifi-qr 0700 / Restart=always），旧 unit 备份。
- `systemctl enable --now` 后 active；PID 15886 `/proc` Groups=`[987,989]` 含 robot；socket `600 btd:btd`。
- 回滚：`systemctl disable --now md-wifi-qr.service` + 删 unit + `daemon-reload`，脚本从 `.bak` 恢复。

### 2.3 验证（证据 `qr-daemon-deploy.json` / `qr-daemon-verify.json`）
- 部署 `QR_DAEMON_DEPLOY_OK` → 判定 `QR_DAEMON_DEPLOY_VERIFIED`。
- 以 btd 用户触发：`accepted=true` 但 `action=rejected / reason=not_armed / phase=CONNECTED`——**已连网时状态机拒绝扫码，门控生效**（没有取帧、没有调 net.connect）。
- 负对照 nobody：连脚本/触发入口即 `PermissionError` ⇒ `QR_DAEMON_VERIFY_VERIFIED`。
- journal 无 Traceback、无凭据。
- 工具自检：守护 9/9（含多余字段拒、错误命令拒、非 dict 拒、密码不回包），判定器 8/8（含 nobody 假绿、门控绕过、traceback 三组负对照）。

### 2.4 边界
**触发源未接**：守护提供的是受权限保护的显式入口，App/BLE/物理按钮侧尚未发 `scan` 命令；当前 WiFi 已连，触发本来就该被拒。端到端解码仍需：断网进入 BLOCKED + 摆一张真二维码 + 显式触发。取帧≠解码在本轮依然成立。

## 3. 防火墙 A1：BLOCKED（诚实记录，不硬做）
板上没有 iptables/ip6tables/nft。装包属系统写入（不是本轮授权的低风险软件改动）；替代的 systemd `IPAddressDeny=/IPAddressAllow=` drop-in 虽不依赖 iptables，但需要用户确认可信网段（当前 LAN=192.168.50.0/24，其他网段/访客网络影响未确认），且会影响 mediad 全部监听端口，**本轮不做**。现状 8443/8080 仍是 `0.0.0.0` 明文，bench 设计可接受，home 上线前必须处理。

## 4. 门禁与产物
- 统一门禁新增 §4.16（PIN 9 判据）、§4.17（扫码常驻 19 判据），工具判据 **540 → 549 → 568**；全量 `ALL_SELFTESTS_PASS` rc=0。
- 新工具：`md_pin_change_board.py`、`md_pin_judge.py`、`md_wifi_qr_daemon.py`、`md_wifi_qr_trigger.py`、`md_qr_daemon_{deploy,verify,judge}_board.py`、`md_qr_daemon_judge.py`、`md_soft_harden_recon_board.py`。
- 证据：`soft-harden-recon.json`、`pin-change.json`（脱敏）、`qr-daemon-deploy.json`、`qr-daemon-verify.json`。

## 5. 不变边界
本轮改了配对 PIN 与新增了一个常驻服务，**不改变** `ship_verdict=NOT_SHIPPABLE`：整机舵机未接、HOME/五项/重校零位仍 BLOCKED；ToF 摆靶、摆码解码、sound 听感、mouth 物理动作均未在软件侧闭环。
