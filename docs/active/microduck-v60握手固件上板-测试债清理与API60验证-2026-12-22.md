# MicroDuck v60 握手固件上板：遗留测试债清理与 API60 验证（2026-12-22）

## 0. 本轮范围与用户指令

- 用户：「把需要更新的都更新一下」→ 把 v60 handshake backport 从「已编译未刷板」推进到板上生效。
- 用户：「既然是遗留测试债，是不是可以清理掉」→ 清理 65D/mouth-family/goal_raw/hearing/v60 累积留下的 `robotd` bin 测试**编译错误**。
- 边界：只改测试构造与可见性，不改生产逻辑语义；物理门未开，零起身 intent，零训练触碰。

## 1. 遗留测试债：17 个编译错误 → 0

一手错误清单（`cargo test -p robotd --bin robotd --no-run`，WSL `MicroDuckUbuntu`）：

| 类别 | 报错点 | 修法 |
|---|---|---|
| `ACTION_LEN` 未定义 | `joint_uniform_tests.rs:183`、`unfiltered_skill_tests.rs:75,251` | 14 维期望改 `duck_control::obs::ACTION_LEN`；15 维 `last_action` 改 `[0.0; NUM_JOINTS]` |
| `scatter_action` 15→14 类型不符 | 5 处（joint_uniform 2、selftrained 2、unfiltered 1） | `Observation::scatter_action(&duck_control::obs::policy_joints(&c.last_action))` |
| `Command` 缺 `mouth` | selftrained 2、unfiltered 2 | 补 `..Default::default()`，**不硬写 0**（`Command::default().mouth = mouth_command(mouth_target(0.0))` = −5° 闭合位，见 `duck-control/src/obs.rs:239-247`） |
| `Joint` 缺 `goal_raw` | `raw_stream.rs:512` | 补 `goal_raw: 0`（`duck-control/src/feetech_snapshot.rs:44` 为 `i32`） |

**两个编译不报的静默错位**（铁律：静默 bug 出在自己那一行的语义差）：

1. `unfiltered_skill_tests.rs:95` 原用 `for (slot, joint) in (0..NUM_JOINTS).filter(...).enumerate()` 的 `slot`（0..13）去索引 15 维 `c.last_action`，mouth（index 9）之后全部错一位。改为直接用 `joint` 索引。
2. `selftrained_checks.rs:778` 原用 `trained.last_action[j]`（j 0..13）对 14 维 `record.raw_actions[j]`，同样错位。改为先 `policy_joints(&trained.last_action)` 投影再比。

`duck-control/src/obs.rs:275` 的 `policy_joints` 由 `pub(crate)` 改 `pub`（唯一生产可见性改动，不改行为）。备份：4 个测试文件均留 `*.bak-before-testcleanup-20261222`。

### 验证结果（串行 `--test-threads=1`，排除 process-scoped deployment 全局状态并发干扰）

- `duck-ipc-proto`: **55 passed / 0 failed**。
- `duck-control`: **256 passed / 5 failed**；5 个失败均为 `packaging/roller/**`、`packaging/models/**` 的 `policy.onnx` 未复制进 evidence 副本（`Contract::load` → `No such file or directory`），基线固有，与本次改动无关。
- `robotd --bin`: **311 passed / 21 failed / 2 ignored**；失败分布：
  - 配置不匹配 2（`kick_left` vs 测试期望 `stand_test`：`selftrained_checks.rs:112`、`joint_uniform_tests.rs:209`）；
  - 其余 19 分布在 `feetech_recovery_tests.rs`（全局 deployment 状态 `Home already initialized`、空 twist 索引）、`main.rs`（mode switch）、`raw_stream.rs`（`bus_status` phase 优先级未生效）、`roller.rs`（ONNX 缺失）、`stability_tests.rs`（超时）——**均在我未改动的文件**。
- 我改动过的维度投影测试全部通过：`control::unfiltered_skill_tests` 模块 0 失败；joint_uniform/selftrained 各仅上述 1 个配置不匹配失败，投影断言全绿。

**结论**：编译债清零；剩余运行时失败是既有资源/配置/全局状态债，不伪造通过（`UNVERIFIED≠PASS`）。

## 2. 固件编译与刷板

- 交叉编译：`cargo zigbuild --release --target aarch64-unknown-linux-gnu.2.31 -p robotd`，`CARGO_ZIGBUILD_ZIG_PATH=/root/.local/bin/zig`，`BUILD_RC=0`。
- 产物：`target/aarch64-unknown-linux-gnu/release/robotd`，size `7110896`，`Machine: AArch64`，sha256 `92b813cbbf3d65bb11302c883eb8a313c8ef7eccb3123a683a05420942950177`。
  - 与测试债清理前 sha 一致 ⇒ 测试代码改动与可见性改动不改变 release 产物。
- 护栏：上传后板上 sha 一致；本地备份 `robotd.before-hearing-20261222`，板上备份 `/opt/robot/fanhao/robotd.before-v60-handshake-20261222`（sha `2193400d…`）。
- 最终运行态：`/proc/<pid>/exe` sha = `92b813cb…`，`systemctl is-active robotd = active`，PID `102538`。

## 3. 🔴 错误 73：systemd `Restart=always` 导致「磁盘新、内存旧」

- 现象：磁盘 `/opt/robot/fanhao/robotd` sha 已是 `92b813cb…`，但 `systemctl stop robotd` 后进程立刻被拉起（PID 61866 → 97408 → 101273）；`/proc/97408/exe` 显示 `(deleted)` 且 sha 仍是旧 `2193400d…`；autod 继续报 `unknown field client` / `predates v60`。
- 一手：`systemctl cat robotd` 显示 `Restart=always`、`RestartSec=2s`。显式 stop 后 systemd 立即重新 exec，而此时 `install`/`mv` 尚未执行（前一条串联命令因 sudo 只作用于首条而失败），新进程映射旧 inode；随后 `systemctl start` 看到服务已运行，不做任何事。
- 正确判据：**磁盘 sha 新 ≠ 运行态新**。必须回读 `/proc/<pid>/exe` 的 sha（`sha256sum /proc/<pid>/exe`，需 root），不是只看磁盘文件。
- 正确修法：磁盘替换完成后 `kill -9 <pid>` 强制一次全新 exec，再回读运行态 sha。本轮执行后 PID 102538 的 `/proc/<pid>/exe` sha = `92b813cb…`。
- 附带：`mdsudo.sh` 内 `sudo -S -p '' $*`，串联命令只有第一条带 sudo；`systemctl stop … && install …` 的 `install` 会权限被拒。需逐条单独提权。

## 4. v60 handshake 板上验证（全绿）

工具：`.workbuddy/evidence/_ssh_helper/verify_v60_handshake.py`（经 `python3 -` stdin 传入板上执行，零物理运动：twist 全零、head 回写 state 读到的原值；不发 stand/init/enable）。

| 项 | 结果 |
|---|---|
| `hello` 带 `client` | `{"api_version":60,"daemon_version":"0.15.1","revision":null}` |
| `state.hearing` | 存在，`{noises:0, petting:false, voices:1}` |
| `robot.move` 零 twist | `error=null`；`move.source = "probe-v60"` |
| `robot.head` 带 `alpha=0.5` | `error=null`，不再 unknown field |
| 物理态 | `policy_before=held` → `policy_after=held`；`head_after=[0,0,0,0]` 未变 |
| **VERDICT** | **PASS** |

autod 侧：新固件生效后启动的 autod（PID 102554，21:39:24）日志不再出现 `refused unknown field client` / `predates v60 api=0`；此前 21:37:01 的拒绝是旧 robotd 时期。

## 5. 🔴 错误 74：state 帧字段是 `move` 不是 `movement`

- 现象：探针读 `state["movement"]` 恒为 null，一度误判 `source` 未透传。
- 一手：`duck-ipc-proto/src/lib.rs:3818-3819`，`#[serde(rename = "move")] pub movement: MoveState`。Rust 字段名是 `movement`，**线上 JSON key 是 `move`**。
- 防错：读 wire 字段先查 `#[serde(rename)]`，不得按 Rust 字段名猜 JSON key。同族还有 `control_loop → loop`。

## 6. 边界

- `ship_verdict = NOT_SHIPPABLE` 维持。
- autod 高阶行为（Voice→回应 quack、Noise→惊动、petting→melt）需物理门开（上力扶正）后真机验；当前 FALLEN/held/kp=- 未上力，**UNVERIFIED**。
- 剩余测试债（ONNX fixture 缺失、配置 `stand_test` vs `kick_left`、全局 deployment 状态、`bus_status` phase 优先级）已登记，未伪绿、未混入本轮提交。
- 零起身 intent、零训练触碰。
