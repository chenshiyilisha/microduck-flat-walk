# L3 语音控制落板 Runbook（2026-12-19）

_状态：**dry_run 版已落板并验证通过**；surface-gate 占位已换为板上真实只读读数（见 §0.2）。live worker 未启动、未采集音频、未发 intent、未碰物理动作。_
_铁律：`UNVERIFIED≠PASS`、`accepted≠物理动作`、`ship_verdict=NOT_SHIPPABLE`。_
_真人命中 / 词表阈值 / 误唤醒率 / peer_cred 仍 `UNVERIFIED`，现场标定后才能谈"喊一声就动"。_

## 0.1 实跑记录（2026-12-19 22:04–22:07，用户拍板"落板 dry_run 版"）

按本 runbook 用 `.workbuddy/evidence/l3-flash-draft-20261219/l3_flash_host.py`（paramiko+凭据文件+host key pin）执行，证据落盘：

| 阶段 | 证据 | 结果 |
|---|---|---|
| 落板前只读预检 | `l3-preflash-probe-20261219.json` | model 目录已存在（4 文件齐）、无 KWS worker 进程、dsnoop `aic3104` 可用、surface-gate/kwsd 用户/unit 均不存在（干净） |
| 板侦察（前/后） | `l3-preflash-board-recon-20261219.json` / `l3-postflash-board-recon-20261219.json` | robotd 等 6 服务落板前后均 active running，socket 不变 → 零影响 |
| deploy | `l3-flash-deploy-20261219.json` | `L3_DEPLOY_OK`：备份 `l3-kws-preflash-20261219-220547.tar.gz`、worker sha `845c3bf7…`、`kwsd uid=982 groups=989(robot)`、deps_ok=True、`systemd-analyze verify` rc=0、服务未启动 |
| verify | `l3-flash-verify-20261219.json` | `L3_DRYRUN_LINK_OK`：kwsd active、socket `/run/kwsd/kws.sock` 0660、板上 consumer selftest 13/13、注入 `坐下/起来/走` 全 `OK BLOCKED`、ExecStart 无 `--send-intent`、未启 live worker/未采音频/未发 intent |

**实跑中修的 4 个坑**（都已在脚本里修好，重跑通过）：

1. **sysusers 格式**：原 `u kwsd - - - - - /usr/sbin/nologin`（7 字段）被 `systemd-sysusers` 判 `Trailing garbage`。一手 sysusers.d(5)：`u name ID GECOS home shell` 最多 6 字段、shell 省略默认 nologin；加组用独立 `m user group` 行。改为 `u kwsd - "L3 KWS consumer"` + `m kwsd robot`。
2. **ROOT 坑**（见 §5.1b）：已用镜像根部署修，板上 `parents[3]` 自动正确。
3. **surface gate 缺失**：原 §5.4 说"调用方提供"但板上无文件 → kwsd 启动即失败。落板用 `surface-gate-dryrun-placeholder.json`（全 BLOCKED、明确标注占位），现场必须替换真实读数。
4. **grep 假红**：verify 用 `grep -c send-intent kwsd.service` 数到 2（注释里"不含 --send-intent"），误判有 intent。改为只查 `^ExecStart=` 行。

**当前板上状态（保留，未回滚）**：kwsd.service active（dry_run listener）、kws-worker.service 未启动、**surface-gate.json 已是真实只读读数**（见 §0.2）。要现场真人标定：①确认门状态符合现场预期 ②启动 kws-worker.service（会开麦克风采集）③按现场 SOP 标定阈值。任何异常按 §7 回滚。

## 0.2 surface-gate 占位替换 + dry_run 复跑（2026-12-19 22:22–22:25）

占位文件不是真实安全状态。已用 `l3_surface_gate_probe_board.py`（板侧，只读白名单 `robot.health`/`robot.busStatus`/`robot.policies` + `robotctl monitor --json` 50Hz 帧）生成真实 gate，证据 `.workbuddy/evidence/l3-surface-gate-real-20261219.json`：

| 项 | 结果 |
|---|---|
| 探针自检 | `SELFTEST 15/15 ALL_PASS`（含 torque/homed/policy 三路负对照、缺字段 fail-closed、写方法拒绝） |
| 写板 | `SURFACE_GATE_REAL_WRITTEN`，sha `37df804f…`，权限 640 root:robot；占位备份 `/etc/robot/kws/surface-gate.placeholder-20261219.json` |
| 真实门 | `healthy=true, torque_enabled=false, homed=false, policy_enabled=false, all_joints_fresh=true, safe_to_actuate=false` |
| 坐起状态 | 主路径抓到 27 帧 `policy=held`（非 sit/stand ⇒ 保守 `UNKNOWN`），备用 `robot.policies.sitting=false`；未把不可映射帧硬翻成 UP |
| 生效 | `systemctl restart kwsd.service` rc=0、is-active=active（消费者启动时读 gate 文件） |
| 复跑 dry_run | `L3_DRYRUN_LINK_OK`：板上 selftest 13/13、注入 `坐下/起来/走` 全 `OK BLOCKED`、ExecStart 无 `--send-intent`、journal 无 intent、worker 未启、音频未采 |

**诚实边界**：首轮只读采样曾读到 `native.torque_enabled=true`，复采为 `false`；本轮以复采保守值写入，成因 UNVERIFIED（未发 intent、未碰 torque，不能把差异归因为本次操作）。`policy=held` 的坐起语义未做真人正对照，仍 UNKNOWN。真人命中 / 词表阈值 / 误唤醒率 / peer_cred 不变。

_以下为原草案命令正文（供现场逐条执行/复核）；§5 已按 ROOT 坑与实跑更新。_

## 0. 一手依据（为何这样落）

| 结论 | 一手来源 | 查证日 |
|---|---|---|
| worker 现状：手动独立进程、无 autostart、no robotd/intent、stdout 打 KWS_HIT | `kws-onboard-final-20261213.json:17,53` | 2026-12-13 |
| worker 编译链：预下载静态库 + `SHERPA_ONNX_LIB_DIR` 跳过 ureq 挂死，产物 sha `e425cae2…` | `kws-worker-src/build_kws_worker.sh` + `compile_aarch64.log` | 2026-12-13 |
| 板上 Python 可用：`padd.service ExecStart=/usr/bin/python3 .../startup_gate.py` | `ps5-pad-stack-probe.json` | 2026-12-05 |
| 板上 robot 组 + radxa 用户 + 0660 socket 范式 | `board-recon-recheck-20261213.json` / `configd main.rs:21` | 2026-12-13 |
| framing 单换行 NDJSON、无 id notification 不回包 | `duck-ipc-proto lib.rs:10-13,961,1846` | 2026-12-19 |
| 消费者/生产者 systemd 加固范式 | `autod.service:21-62` / `tofd.service:19-54` | 2026-12-16/19 |
| 坐起状态 50Hz `state.policy` 实时流为主、`robot.policies.sitting` 备用 | `autod/src/main.rs:17,630-639,1040` | 2026-12-19 |
| `sit_toggle` 反向开关：UP 时再按会坐下、SITTING 时再按会起身 | `duck-ipc-proto lib.rs:2479` / `control.rs:454-470` | 2026-12-19 |

## 1. 交付物清单（本目录）

- `worker_client_main.rs` —— worker 单向 client 源码草案（基于已上板 main.rs，只加 `--socket`）
- `kwsd_consumer.py` —— 消费者 listener 草案（复用 bridge/gate，默认 dry_run）
- `kwsd.service` / `kws-worker.service` —— 两份 systemd unit 草案
- `FLASH_RUNBOOK.md` —— 本文件

配套已验证组件（不重写，直接复用）：
- `.workbuddy/scripts/microduck-rpc-capability/md_kws_transport_contract.py`（27/27）
- `.workbuddy/scripts/microduck-rpc-capability/md_voice_bridge.py`（19/19）
- `.workbuddy/scripts/microduck-rpc-capability/md_voice_command_gate.py`（32/32）
- `microduck-software/tools/md_kws_command_words.py`（11/11）

## 2. 拍板门（执行前逐条确认，缺一不可）

1. **落板四项**全部 `FLASH_REQUIRED`：worker client 化 / 消费者 listener / bridge 适配 / seq 遥测。
2. **物理门**独立拍板：torque off / homed=false / policy off 时所有物理动作 BLOCKED；
   站立/HOME/0x0B/上力/寄存器写仍是独立拍板项，与刷机授权是两回事。
3. **真发 intent 开关**独立拍板：本草案默认 dry_run，只产计划不连 robotd。
4. **真人命中 / 词表阈值 / 误唤醒率 / peer_cred UID** 现场标定，当前 `UNVERIFIED`。

## 3. 备份（任何写板第一步）

```bash
# 在板上（192.168.50.216），口令仅 stdin，不进日志
ssh radxa@192.168.50.216 'sudo tar czf /home/radxa/l3-kws-preflash-$(date +%Y%m%d-%H%M).tar.gz -C /opt/robot kws && ls -la /home/radxa/l3-kws-preflash-*.tar.gz'
# 已验证的既有回滚点仍保留：
#   journald 持久化: /home/radxa/rollback-blackbox.sh
#   F02+低电:         /home/radxa/microduck-f02-backup-20261212/
#   wake-greet:       /home/radxa/microduck-wakegreet-backup-20261212/
```

## 4. 编译（WSL 侧，交叉编译 aarch64）

```bash
# 4.1 把 worker_client_main.rs 覆盖进编译源（先备份原 main.rs）
cd <repo>/.workbuddy/evidence/kws-worker-src
cp src/main.rs src/main.rs.pre-l3-client-$(date +%Y%m%d)
cp ../l3-flash-draft-20261219/worker_client_main.rs src/main.rs
# 4.2 用已验证脚本编译（预下载静态库路径在 .prebuilt-libs/，跳过 ureq 挂死）
bash build_kws_worker.sh aarch64
# 4.3 校验产物（必须真跑，不吞 rc）
ls -la target/aarch64-unknown-linux-gnu/release/md-kws-worker
sha256sum target/aarch64-unknown-linux-gnu/release/md-kws-worker
# 4.4 本机 x64 先冒烟 wav 模式（零回归：--wav 仍走 stdout）
bash build_kws_worker.sh x86_64
target/release/md-kws-worker --model model --keywords keywords.txt --wav test_silence.wav
```

**判据**：aarch64 产物存在且可执行；x64 wav 模式输出 `KWS_NONE`（静音零误唤醒，对齐 `kws-onboard-final-20261213.json:29`）。编译失败 → 停，不部署。

## 5. 部署（拍板后执行；按顺序，任一步失败即回滚）

```bash
# 5.1 传新二进制 + L3 词表 + 消费者脚本 + 两个 unit（radxa 用户 sftp 需 sudo 建目录/chown，
#     一手：kws-onboard-final-20261213.json:18 /opt/robot root:root 755 的坑）
ssh radxa@192.168.50.216 'sudo mkdir -p /opt/robot/kws /etc/robot/kws && sudo chown -R radxa:radxa /opt/robot/kws'
scp target/aarch64-unknown-linux-gnu/release/md-kws-worker radxa@192.168.50.216:/opt/robot/kws/md-kws-worker
scp <repo>/.workbuddy/evidence/l3-command-keywords-20261219.txt radxa@192.168.50.216:/opt/robot/kws/keywords-l3.txt

# 5.1b 【ROOT 坑修复·必做】消费者的 load_components() 用 spec_from_file_location 按
#   ROOT=parents[3] 加载 bridge/gate/contract/wake + surface json。若只拷消费者脚本到
#   /opt/robot/kws/，parents[3]=/opt → 四个组件全找不到 → 板上必 FileNotFoundError。
#   修复：在板上建镜像仓库根 /opt/robot/kws/l3repo，按仓库相对路径原样部署五个依赖，
#   使每个文件的 parents[3] 自动等于镜像根（与开发时 <repo> 层级一致），零改已验证代码。
MIRROR=/opt/robot/kws/l3repo
ssh radxa@192.168.50.216 "sudo mkdir -p $MIRROR/.workbuddy/scripts/microduck-rpc-capability $MIRROR/.workbuddy/scripts/microduck-stable-motion $MIRROR/.workbuddy/evidence/rpc-capability-20261204 $MIRROR/.workbuddy/evidence/l3-flash-draft-20261219 && sudo chown -R radxa:radxa $MIRROR"
# 消费者（其 parents[3] 必须 = MIRROR：所在目录是 MIRROR/.workbuddy/evidence/l3-flash-draft-20261219/）
scp <repo>/.workbuddy/evidence/l3-flash-draft-20261219/kwsd_consumer.py radxa@192.168.50.216:$MIRROR/.workbuddy/evidence/l3-flash-draft-20261219/kwsd_consumer.py
# bridge 依赖链（bridge→gate+wake+surface；contract→bridge；全部按原相对路径）
scp <repo>/.workbuddy/scripts/microduck-rpc-capability/md_voice_bridge.py radxa@192.168.50.216:$MIRROR/.workbuddy/scripts/microduck-rpc-capability/
scp <repo>/.workbuddy/scripts/microduck-rpc-capability/md_voice_command_gate.py radxa@192.168.50.216:$MIRROR/.workbuddy/scripts/microduck-rpc-capability/
scp <repo>/.workbuddy/scripts/microduck-rpc-capability/md_kws_transport_contract.py radxa@192.168.50.216:$MIRROR/.workbuddy/scripts/microduck-rpc-capability/
scp <repo>/.workbuddy/scripts/microduck-stable-motion/md_kws_wake_bridge_judge.py radxa@192.168.50.216:$MIRROR/.workbuddy/scripts/microduck-stable-motion/
scp <repo>/.workbuddy/evidence/rpc-capability-20261204/ai-intent-surface.json radxa@192.168.50.216:$MIRROR/.workbuddy/evidence/rpc-capability-20261204/
# 校验：板上按依赖清单逐个确认存在（缺任一即停，不启动服务）
ssh radxa@192.168.50.216 "for f in \
  $MIRROR/.workbuddy/evidence/l3-flash-draft-20261219/kwsd_consumer.py \
  $MIRROR/.workbuddy/scripts/microduck-rpc-capability/md_voice_bridge.py \
  $MIRROR/.workbuddy/scripts/microduck-rpc-capability/md_voice_command_gate.py \
  $MIRROR/.workbuddy/scripts/microduck-rpc-capability/md_kws_transport_contract.py \
  $MIRROR/.workbuddy/scripts/microduck-stable-motion/md_kws_wake_bridge_judge.py \
  $MIRROR/.workbuddy/evidence/rpc-capability-20261204/ai-intent-surface.json ; do \
  test -r \"\$f\" || { echo MISSING \$f; exit 9; }; done; echo ALL_DEPS_PRESENT"

# 5.2 建 kwsd 用户/组（非特权 intent-client 范式，同 autod.service:27-32）
# 一手 sysusers.d(5)：u name ID GECOS home shell（shell 省略默认 nologin，最多 6 字段）；
#   加已有组用独立 m 行。原 7 字段写法被判 Trailing garbage（见 §0.1 坑 1）。
ssh radxa@192.168.50.216 'printf "u kwsd - \"L3 KWS consumer\"\nm kwsd robot\n" | sudo tee /etc/sysusers.d/kwsd.conf && sudo systemd-sysusers /etc/sysusers.d/kwsd.conf && sudo usermod -aG robot kwsd && id kwsd'

# 5.3 装 unit（kwsd 先、worker 后；先不 enable，手动起验证）
#   kwsd.service 的 ExecStart 已指向镜像根下的消费者（见 §5.1b ROOT 坑修复）。
sudo cp kwsd.service /etc/systemd/system/kwsd.service
sudo cp kws-worker.service /etc/systemd/system/kws-worker.service
sudo systemctl daemon-reload
sudo systemctl start kwsd.service
systemctl status kwsd.service        # 必须 active(running)
sudo systemctl start kws-worker.service
systemctl status kws-worker.service  # 必须 active(running)

# 5.4 surface-gate.json 已改为板上只读探针生成（禁止手填/伪造门状态）：
#   <venv-paramiko>/python.exe .workbuddy/evidence/l3-flash-draft-20261219/l3_surface_gate_host.py
#   板侧依次：robot.health/busStatus/policies（只读）→ robotctl monitor --json 50Hz 帧
#   → 写 /etc/robot/kws/surface-gate.json → 重启 kwsd → 重跑 dry_run 验证。
#   sit_state 主路径 state.policy 仅 sit/seated→SITTING、walk/stand→UP；
#   held/rise 等不可映射值保守 UNKNOWN，绝不硬翻。
```

## 6. 验证（默认 dry_run，只产计划不发 intent）

```bash
# 6.1 看消费者日志：事件进来、逐行校验、bridge 编排、门关时 BLOCKED
journalctl -u kwsd.service -f
# 期望：KWS_HIT 事件被 decode，物理门关 → verdict=BLOCKED，无 intent 发出

# 6.2 看 worker 日志：socket 通道建立、无 KWS_EVENT_DROPPED 洪泛
journalctl -u kws-worker.service -f

# 6.3 确认 dry_run：kwsd.service 不含 --send-intent；抓 robotd 连接确认消费者没连
ss -xl | grep kwsd            # 只应有 /run/kwsd/kws.sock
journalctl -u kwsd.service | grep -i 'intent'   # 应只见"计划"，无"已发送"
```

**判定**：消费者 active、事件流 decode 成功、门关 BLOCKED、无 intent 发出 → 离线链路在板上跑通。
**这不等于语音可动**：真人喊话命中、词表阈值、误唤醒率仍 `UNVERIFIED`，须按现场 SOP 标定。

## 7. 回滚（任一步失败或异常立即执行）

```bash
# 7.1 停服务
sudo systemctl stop kws-worker.service kwsd.service
sudo systemctl disable kws-worker.service kwsd.service

# 7.2 恢复原 worker（或整目录回滚）
sudo tar xzf /home/radxa/l3-kws-preflash-<时间戳>.tar.gz -C /opt/robot
# 或彻底删除本次新增：worker/词表 + 整个镜像仓库根（含五个依赖）+ 两个 unit
sudo rm -rf /opt/robot/kws/md-kws-worker /opt/robot/kws/keywords-l3.txt /opt/robot/kws/l3repo
sudo rm -f /etc/systemd/system/kwsd.service /etc/systemd/system/kws-worker.service
sudo systemctl daemon-reload

# 7.3 验证回到原状态：worker 仍可手动 wav 模式运行，robotd health 不变
ssh radxa@192.168.50.216 'robotctl health'   # 期望与刷前一致（rc=5=degraded 是已知常态）
```

## 8. 现场门（脚本永远不能替代）

- 真人喊 坐下/起来/走 是否命中 KWS_HIT：唯一正对照，需人声按 `microduck-KWS真人现场标定SOP-2026-12-14.md`。
- 词表 `:score #threshold`：工程初值（0.35 等），须现场标定，非一手定值。
- peer_cred UID：kwsd 只允许 worker UID，需实测 worker 运行 UID 后填 `--allowed-uid`。
- gate 新鲜度：`surface-gate.json` 是一次快照；现场每次真人标定前重跑 §5.4 探针，禁止拿旧门状态当实时状态。
- 物理动作：即便门放行，站立/HOME/0x0B/上力仍独立拍板；当前 torque off / not homed / policy off 下全 BLOCKED。
- 24h 误唤醒率 / 功耗：未做，`UNVERIFIED`。

**ship_verdict = NOT_SHIPPABLE**
