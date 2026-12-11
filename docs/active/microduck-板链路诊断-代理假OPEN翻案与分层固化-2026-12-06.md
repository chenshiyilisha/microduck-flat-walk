# MicroDuck 板链路诊断：代理假 OPEN 翻案与分层固化（2026-12-06）

_用户问「板子还连不上吗」触发复探；结论先行：**连不上，且前四轮"TCP22 OPEN ⇒ sshd 抖动"的判因是错的——TCP OPEN 是本机代理层的假 OPEN**。已把该坑固化为分层判定器并订正门禁与记忆。全程零认证、零写板、零 intent、零物理动作。_

## 0. 结论与订正

| 项 | 前四轮判断（错） | 本轮订正（有证据） |
|---|---|---|
| `TCP22 OPEN` | 板在线、sshd 已 accept | **假 OPEN**：不存在的私网 IP 任意端口也 OPEN |
| `paramiko 10054` | sshd 握手层抖动 | 代理应答没有 SSH identification string，读首行即被重置 |
| 本轮不写板理由 | sshd 层不可靠 | **板不在链路上**（ping 100% 丢包 + 假 OPEN），无板可写 |

同一坑 12-02 文档 `microduck-板载行为深挖-health快照实证-2026-12-02.md` §0 已记过（当时 `HTTP_PROXY=http://127.0.0.1:52998`，两候选 22/9999/80 全 OPEN）——**重复踩**，故本轮固化成判据。

## 1. 一手证据（13:20:20–13:20:52 实测）

| 探测 | 结果 | 判读 |
|---|---|---|
| `ping 192.168.50.216` | 100% 丢包 | 板不在链路上 |
| `192.168.50.216` 端口 1/22/80/443/9999/22222/54321/65534 | 全 OPEN | 正常主机不可能全端口开 |
| `192.168.50.254`（不存在）22/9999 | 全 OPEN | **不可达 IP 负对照 → 假 OPEN** |
| `10.255.255.1`（不存在）22/9999 | 全 OPEN | 同上，第二个独立负对照 |
| `203.0.113.99`（公网 TEST-NET-3）22/9999 | CLOSED/Timeout | 代理只对私网段造假 |
| banner | EMPTY | 无 `SSH-2.0-...` identification string |
| 环境 | `HTTP_PROXY=http://127.0.0.1:22768`、`NO_PROXY=127.0.0.1,localhost,::1` | 板 IP 不在 NO_PROXY |

协议锚（逐字落盘 `.workbuddy/evidence/bridge-experience-sources/`）：
- RFC 4253 §4.2（2006-01，sha `b47117330515…`）："When the connection has been established, both sides MUST send an identification string." / "SSH-protoversion-softwareversion SP comments CR LF"
- paramiko `Transport._check_banner()`（venv 实装，sha `b6aebd659ce8…`）：`readline()` 抛异常 → `"Error reading SSH protocol banner" + str(e)`
- Microsoft Winsock error codes：`WSAECONNRESET` 10054 = "An existing connection was forcibly closed by the remote host."（摘要级，沙箱未落逐字 HTML，判据不依赖它）

## 2. 固化：分层判定器 `md_board_link_diagnose.py`

四层自下而上（栈工排障顺序），第一个 FAIL 即停，下游 SKIP：
- **L0_TCP**：22 OPEN + 9999 CLOSED + **不可达 IP 对照**；假 IP 也 OPEN ⇒ `L0_PROXY_FAKE_OPEN`，整条 TCP 观测作废
- **L1_SSH_BANNER**：banner 必须以 `SSH-2.0-`/`SSH-1.99-` 开头（RFC 4253 §4.2），否则细分为 RESET / EMPTY / MISMATCH
- **L2_AUTH_HOSTKEY**：认证与 host key 锚定（工具本身不认证、口令不进 argv）
- **L3_SERVICE_BUS**：服务 active 且总线 fresh

`null`/缺失 = SKIP（Absent fields are not evidence），不放行写板；全 PASS 也只放行"低风险软件项"，物理门独立关闭。

`next` 是命令式短句（栈工"工具返回值用指令不用反问"）；L0 假 OPEN 时输出 `disable proxy / use real LAN route, then re-probe; do NOT write board`。

## 3. 验证

- 判定器 selftest `15/15 ALL_PASS`（含假 IP OPEN 覆盖表层 TCP OPEN 的负对照）
- 真证据 `BOARD_LINK_DIAG_OK BOARD_LINK_BROKEN broken=L0_TCP detail=L0_PROXY_FAKE_OPEN n_pass=21 n_fail=0`
- 审计 CLI 白名单 17→18，`--run board-link` rc=0；`--verify-evidence PASS 138 FAIL 0`（30 + 18×6）
- 统一门禁 `GATE_RC=0`、`ALL_SELFTESTS_PASS`，工具判据 **1381→1423**（§4.40 162→168、§4.45 新增 36）
- 两 Skill 注册有效；`opensource-contrast-audit/references/pitfalls.md` §16 回写本坑

## 4. 踩坑订正过程（诚实记录）

1. 第一版判定器把观测 JSON 里 `neg_port_9999_closed=true`（沿用旧结论）当真 ⇒ L0 PASS、判到 L1 reset。真探测发现 9999 已 OPEN ⇒ **观测字段本身错**，订正为 false 并补 `fake_ip_tcp22_open=true`／`ping_loss_pct=100`。
2. 订正后真证据 1 FAIL：`downstream_skipped=['FAIL','FAIL','SKIP','SKIP']`——L0 已判观测被污染，L1 仍拿被污染的 banner 判 FAIL。改为 L0 非 PASS 时 L1 一律 SKIP，_selftest 与真证据全绿。
3. CLI 计数误算：以为加一项审计使证据 +3（141），实际每项审计固定 6 判据 ⇒ 138。门禁假红一次后修正。

## 5. 边界

- 物理门仍全关；`0x0B`/HOME/torque/寄存器/写 intent 一律未碰；`ship_verdict=NOT_SHIPPABLE` 不变。
- 未加 MCP server、未改 `mcp.json`。
- 板要真正连上，需用户侧先解决**代理对私网地址假 OPEN**：把板 IP 加进 `NO_PROXY` 或走真实 LAN 路由；本工具不自行改代理配置。
