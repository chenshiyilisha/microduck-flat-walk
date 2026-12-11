# 家庭安全加固方案（一手依据 + 逐项待用户确认，2026-12-04）

_状态（21:47 更新）：B 方案已落地——PIN 已换成随机 6 位（明文只在会话中告知用户，未落盘），证据 `pin-change.json` 判定 `PIN_CHANGE_VERIFIED`。A 方案 BLOCKED（板上无 iptables/nft，systemd drop-in 需确认可信网段，未做）。C 方案未动。详见 `microduck-软件侧收口-PIN更换与扫码常驻-2026-12-04.md`。_
_证据：`.workbuddy/evidence/rpc-capability-20261204/rpc-capability-v3.json`（PIN/端口）、`board-recon-20261204/board-recon.json`（暴露面）。_
_一手来源：pollen-robotics/microduck `docs/design/architecture.md` §7、`docs/design/remote-access-design.md` §3.2/§5.2/§7/§10（WebFetch 2026-12-04）。_

## 0. 一句话结论（先纠正一个常见误判）

**8443 明文 ws / 8080 HTTP 是官方 LAN-only 设计意图，不是配置错误**：一手 `remote-access-design.md` §3.2 表格明确 `local side auth = none`、`§5.2` 确认 `ws://<robot>:8443` 无需 account/lease/relay；`architecture.md` 明确 "network transport requires a token" 针对的是**跨 WAN 的 rendezvous 路径**，不是 LAN。所以：

- bench / 可信 LAN：现状可接受，**不要为了"加密"去动它**（会破坏 App 直连和 LAN 恢复路径——§1 不变量"local mode must not depend on any of it"）。
- 家庭上线真正要防的是三件事：① 设备被暴露到 WAN/不可信 LAN；② 出厂 PIN 未改导致任意人可配对；③ WiFi 凭据经 BLE 明文写入。

## 1. 现状（板上实证）

| 面 | 板上实测 | 官方设计意图 | 差距 |
|---|---|---|---|
| `0.0.0.0:8443` mediad 信令 | 明文 `ws://`，零鉴权 | LAN auth=none（设计如此）；WAN 需 token/rendezvous | 无差距，但**绑定 `0.0.0.0` 而非 `127.0.0.1`** 使 LAN 任意 peer 可达 |
| `0.0.0.0:8080` duck console | HTTP 200（88KB 单页，自述 "served over http, never https"） | console 是 LAN 页面 | 同上，LAN 任意 peer 可读/可点 |
| BLE pairing PIN | `000000`，`is_default=true` | 制造时逐机生成+打印，"PIN cannot share identity because identity is published in advertisement" | **未配置态**，家庭必须设唯一 PIN |
| BLE provisioning | just-works（PIN 000000） | "BLE provisioning writes carry wifi credentials: that characteristic **must be paired + encrypted**" | WiFi 凭据明文风险 |

## 2. 三项加固方案（按性价比排序，逐项待确认）

### 方案 A：网络层收敛（最低风险，推荐先做）
**目标**：把 8443/8080 从 `0.0.0.0` 收到仅 LAN 可达 + 阻断 WAN 转发，而不是改 mediad 代码。
- A1：`iptables`/nftables 限制 8443/8080 仅允许可信 LAN 网段（如 `192.168.50.0/24`），拒绝其它来源；禁止从 WAN 口转发。
- A2：确认路由器未开 UPnP/DMZ 指向本机；关闭不必要的端口映射。
- A3（可选）：把 console 8080 改用 SSH 隧道访问（`ssh -L`），不直接监听 LAN。
- **影响面**：只动防火墙规则，不碰 mediad/App/配对；可 `iptables -F` 或删规则回滚。
- **不改** 8443 的 `ws://` 明文（LAN 设计如此，改 TLS 会破坏 App 直连）。

### 方案 B：改配对 PIN（中等风险，需物理/流程配合）
**目标**：把 `000000` 换成每机唯一 PIN。
- B1：通过 configd 的 pairing 接口/配置设置新 PIN（先只读确认写入路径与命令，属写类，须单独授权）。
- B2：把新 PIN 记录到用户的配对流程（App 输入），不要再打印默认值。
- **影响面**：改完所有已配对设备可能需重新配对；必须确保用户手里有 PIN，否则会把自己锁在外面。
- **一手依据**：`architecture.md` 开放问题明确 PIN 是 per-device provisioning state，必须制造时生成/记录/打印。
- **回滚**：保留旧 PIN 直到新 PIN 实测配对成功。

### 方案 C：BLE provisioning 加密（高风险，可能要改固件）
**目标**：让 WiFi 凭据写入 characteristic 走 paired+encrypted。
- C1：先只读确认当前 GATT characteristic 的 permissions（encrypt/authenticate 标志）——板上/源码两侧核。
- C2：若为 just-works 无加密，评估是否能仅靠 BlueZ 配置开启 bonding+MITM，避免改 Rust 固件。
- **影响面**：可能影响 App 配网流程；改固件需重训/重烧？——不，配网属 configd/BLE 层，不碰策略，但改 Rust 需交叉编译+重启服务。
- **结论**：本轮**不建议动**，先出评估；等 A/B 做完、确有必要再排期。

## 3. 不变的诚实边界

- 这三项都是**网络/配网层**加固，**不改变** `ship_verdict=NOT_SHIPPABLE`：整机舵机未接、五项判据未过才是硬阻塞。
- `000000` 是板上实锤（`system.pairingPin is_default=true`），不是我推测；但"官方 dev default 是 000000"是**错的**，一手文档未支持——板上值只说明这台样机未配置。
- 8443 明文是 LAN 设计意图，**不要误当漏洞去"修"**；真正要做的是别让它出 LAN。

## 4. 待用户逐项确认

- [x] 方案 B1：2026-12-04 21:39 已设唯一 PIN（用户确认「都落地」，由我生成；明文仅会话告知）。回滚=写回 000000。
- [ ] 方案 A1/A2：**BLOCKED**——板上无 iptables/nft；若走 systemd `IPAddressDeny=` drop-in，请确认可信网段（当前 LAN=192.168.50.0/24）与是否接受影响 mediad 全部端口。
- [ ] 方案 C：是否要排期评估 BLE 加密？（本轮不动）

网络规则与固件本轮未改；PIN 已改且验证（nobody 负对照拒绝）。
