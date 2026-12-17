# MicroDuck 上真机现场命令补遗 · 调用入口纠错与到场核对（2026-12-17 18:5x）

> 用途：配合《真机上线验收执行单·一页照做版》和《站立行走现场速查卡》使用，只补两件事——
> ① 现场脚本的**正确自检/调用入口**（几个是非标准 flag，照抄通用写法会报错）；
> ② 到板前**已一手核对过的资产清单**（板一在线不必再逐个找路径）。
> 本补遗**零连板写成**，板当前离线（SSH22 超时）。全程只读核对，零 intent/torque/刷机；`ship_verdict=NOT_SHIPPABLE`。
> 证据：`.workbuddy/evidence/deploy-prep-20261217/hardware-prep-check-1833.json`。

## 0. 板当前态（18:33 一手探测）

- `ping 192.168.50.216`：「接收4/丢失0」是网关 `192.168.50.106` 返回 ICMP「无法访问目标主机」的**假绿**，非板回显；按项目铁律（读数与语义矛盾信语义）判 **板离线**。
- SSH22：`Connection timed out`（mdssh.sh，ConnectTimeout=8）⇒ `BOARD_OFFLINE`。
- 结论：门 0 到板体检（health 退出码即门 / 电压≥7.2V / A7 手柄配对）**此刻做不了**，不拿 12-13 旧板证冒充当前。板上线后从执行单门 0 照做。

## 1. 现场脚本正确调用入口（照抄这些，别用通用写法）

| 脚本 | 自检入口（已真跑验证） | 现场用途入口 | 易踩坑 |
|---|---|---|---|
| `md_a6_subscribe_contract_judge.py` | `--selftest` → 20/20 PASS | `--frame <单帧json> --out <path>` | 在 `microduck-stable-motion/` |
| `md_stand_walk.py` | **大写** `SELFTEST` → `ALL_SELFTESTS rc=0 ALL_PASS` | 阶段 `A`/`B`/`C`（大写） | `--selftest` 小写会 assert 失败 |
| `md_directional_push.py` | `--selftest` → rc=0 | `--plan --direction front --strength light`（先零动作看计划） | 真跑需现场拍板 |
| `md_gamepad_link_judge.py` | `--selftest` → 9/9 | 离线判据，读板证 JSON | 真实路径 `microduck-stand-walk/`，不是 toolbox/stable-motion |
| `md_push_judge.py` | `--selftest` → 16/16 | `--audit` 真判 | 真实路径 `microduck-stand-walk/` |
| `md_record_robotd.py` | **子命令** `selftest` → 5/5 PASS | `record --name a6-subscribe --seconds 8` | 用 `--selftest` 会报 unrecognized |
| `md_stand_walk_readiness_20261216.py` | `--selftest` → ALL_PASS | `--board-online true --eeprom-fold-calibrated true --json` | 在 `microduck-stable-motion/` |
| `md_flat_stand_sop.py` | `--selfcheck` → 20/20 ALL_PASS | `--stage pre/relax/ground/init/locate` | `--selftest` 无效；物理动作逐项 `--apply --yes` 拍板 |

- 两 venv 均在且均含 paramiko 5.1.0：`.workbuddy/.venv-paramiko/Scripts/python.exe`、
  `microduck-software/.venv-mjlab/Scripts/python.exe`（长期记忆「paramiko 仅 mjlab」已过时，一手为准）。
- `md_stand_walk.py`/runner 依赖 paramiko，系统 python 跑会 `ModuleNotFoundError`，必须用上述 venv。

## 2. 到板资产核对（已 EXISTS，板上线直接用）

- SSH 助手 `.workbuddy/evidence/_ssh_helper/mdssh.sh` + `askpass.sh`；口令走 `MD_SSH_PASS`/stdin，不进 argv。
- 站立 SOP `.workbuddy/evidence/_state_recheck_2014/md_flat_stand_sop.py`。
- 抓帧 `.workbuddy/scripts/microduck-live-monitor/md_record_robotd.py`；A6 判据见 §1。
- autod 产物 `.workbuddy/evidence/deploy-prep-20261217/autod-aarch64-release`，
  sha256 `56214615fdd5a215de7a348f85fae7743063209c2fa70aad7ea35bd08ac4f250`（与执行单一致）。部署须显式 `--head-pitch-sign direct`（A1）。
- 零位回滚副本 `/e/tmp/hd1910-calibration.prezero-20261216-183542.toml`（另存 20261214/20261215 两份）。
- 现场速查卡 `docs/active/microduck-站立行走现场速查卡-2026-12-16.md`：急停分级/无 stop 键/X 绑前滚翻/Start 1.5s 受控退出都在，口径仍有效。

## 3. 上线后照做顺序（门序列，摘自执行单）

1. **门 0 只读体检**：ping → `robotctl health --json`（退出码非 0 直接 BLOCKED，不看 JSON 二次解释）→ 电压≥7.2V → `robotctl pad status` 必须 `pad <name> paired` + padd active。`pad none paired` ⇒ 走路阶段 C BLOCKED，先配 Xbox 兼容手柄（xpadneo，别赌 PS5 原生）。
2. **门 1 走路收尾**：站立 SOP（人扶）→ 四方向 light 推 → 强推 → 走路 A/B/C（位移≥5cm、无 fallen/picked_up）。速度只能手柄左摇杆给，脚本不发车。
3. **门 2**：A6 抓一帧 subscribe 核 13 字段 → A1 头向写 intent 探针（需授权）→ A2 obs 基准只读 → A3 ToF 阈值重标。
4. **门 3**：autod 回读 sha → 原子刷 → RPC 健康 → soak → 物理安全门；`robot.autonomous` 最后才开。

## 4. 待拍板 / 诚实边界

- **口令明文**：`microduck-A6现场抓帧操作卡…2026-12-17.md` 与
  `microduck-官方与社区教程借鉴固化…2026-12-17.md` 各含 1 处 SSH 口令明文（历史遗留）。
  本补遗不写口令值、未擅改历史文档；建议到场前改为 `MD_SSH_PASS` 只读注入并清掉明文——**待用户拍板**。
- 站立/上力/写 intent/刷机/走路速度/0x0B 均须现场独立拍板；AI 只读体检/判读/导航。
- 手扶站立≠自主站立，能走几步≠走得稳；任一判据 PASS ≠ `ship_verdict` 可翻绿。
