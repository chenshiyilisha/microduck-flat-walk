# 无身体窗口 · 部署现状与连板核验单（2026-12-18）

> 用户"板子在线了，没有身体，把该部署的都部署了"。**无身体 = 允许刷固件/改配置/装服务（无摔机风险），禁止一切物理动作**（站立/HOME/0x0B/上力/舵机寄存器写/开 autonomous）。
> 本轮一手结论：**从当前主机网络连不上板**，故零部署。本文盘点"该部署的到底还有哪些没部署"，作为连板后一键核验单，避免 AI 重推演。

## 0. 连板一手事实（2026-12-18 09:0x）

- 主机网络：WLAN `192.168.1.209/24`（网关 `.1`），**不在**历史 `192.168.50.x`；`outline-tap0=2.0.0.1`（未动 VPN/路由，遵守铁律）。
- `ping 192.168.50.216` 100% 丢包；TCP 探测 `.216` 全端口"open"但 banner 空、SSH 握手 `Connection reset by peer` ⇒ 中间设备 SYN-ACK 假应答，ICMP/SSH 均不真达。**不能凭 ping 端口判在线**。
- ARP 扫当前网段新增 `.45`(`00:e0:4c:81:68:ab` Realtek OUI)、`.88`。`.88` 有真 SSH banner `OpenSSH_7.4`，但主机指纹 `SHA256:bpPpQtLX...` ≠ 板锚 `SHA256:lIO0pfUc...`，且 radxa 口令被拒 ⇒ **不是我们的板**，未硬试口令防锁定。
- 结论：需用户给出板真实 IP / 接入方式，或把主机切回能与 `.216` 通信的网段。**在此之前不部署**。

## 1. 部署现状盘点（据 12-17 一手证据，均已在板）

| 项 | 板上状态 | 证据 | 本轮是否需再部署 |
|---|---|---|---|
| ① robotd v60 autonomous 字段（B 路线） | **已刷** sha`9435cb3a…`，20:31:46 重启 healthy/50Hz/errors0 | `b-flash-board-verdict-20261217.json` | 否（除非核验 sha 不符） |
| ② autod 开关源 C 产物 | **已持久化** `/opt/robot/autod/autod` sha`5cdbaf25…` + `autod.service.template` + README | `c-autod-board-deploy-20261217.json` | 否（未 cp/enable/start，刻意留现场） |
| ③ `stand_test` 起身技能 | **已装** onnx + robotd.toml skill 条目（duration 后调 9s） | `stand-test-skill-installed-verdict-20261217.json` | 否 |
| ④ wake-greet 唤醒问候 | **已刷**（robotd 含 F02+低电+wake-greet 版 sha`dc4594bf…`） | 长期记忆/当日日志 | 否 |
| ⑤ 低电告警 + F02 固件 | **已刷** | 同上 | 否 |
| ⑥ autod 常驻 enable | **未做**（`autod.service.template` 在 `/opt/robot/autod/`，未 cp 到 `/etc/systemd/system/`、未 enable/start） | `c-autod-board-deploy-20261217.json` | 视现场：版本代差下 enable 会造假就绪，12-17 判定不启用；需拍板 |
| ⑦ 双避障融合接 autod `obstacle.rs` | **未做**（只有独立运行时原型，未改固件） | `dual-avoidance-maturity-refresh-20261218.json` | 需重编+刷板，独立拍板；走路可用≠双避障可跑 |

## 2. 无身体可做 vs 不可做

- **可做（无摔机风险）**：核对板上 sha、cp/enable autod.service（软件态，启后 idle 零 intent）、刷固件/产物、改配置、rm 备份清理（需确认）。
- **不可做（无身体/物理门）**：`robot.autonomous` 开开关（触发站立/起身）、手柄配对、站立/init 上力、走路实测、零位重校/0x0B、任何寄存器写/上力。这些即使板在线也不能远程做——没有身体摆位，开了 autonomous 会空转或摔机风险。

## 3. 连板后核验命令（口令走 askpass，不落 argv/log）

```sh
# 前提：主机能真实 SSH 到板（指纹必须 SHA256:lIO0pfUc...）
bash .workbuddy/evidence/_ssh_helper/mdssh.sh 'hostname; date "+%F %T"; robotctl health 2>&1 | head -40'
# 核对 robotd sha（期望 9435cb3a… 或更新版）
bash .workbuddy/evidence/_ssh_helper/mdssh.sh 'sha256sum /opt/robot/fanhao/robotd'
# 核对 autod 产物（期望 5cdbaf25…）
bash .workbuddy/evidence/_ssh_helper/mdssh.sh 'sha256sum /opt/robot/autod/autod; ls -l /opt/robot/autod/'
# 核对 stand_test 技能条目
bash .workbuddy/evidence/_ssh_helper/mdssh.sh 'grep -n stand_test /opt/robot/.../robotd.toml'
# 无身体确认：busStatus 舵机在线数应为 0/不响应（只看不做）
bash .workbuddy/evidence/_ssh_helper/mdssh.sh 'robotctl robot busStatus 2>&1 | head -30'
```

每项核验后落证据 JSON（含 sha/health/时间戳），与本节期望值比对；不符才按回滚路径修。

## 4. 诚实边界

- 本轮零连板、零刷写、零 intent、零 torque、零 HOME/0x0B、零物理动作。
- "无身体"意味着只能做软件态部署；物理门全部留现场有身体时独立拍板。
- `ship_verdict=NOT_SHIPPABLE` 不变。
