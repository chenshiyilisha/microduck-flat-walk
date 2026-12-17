# 路线 A 注入命令卡 · 隔离克隆预演（2026-12-17）

> 用户「继续」→ 把补训排期方案 §2 路线 A 的"隔离克隆注入 + 10 任务注册验证"做成可预演命令卡。
> **本轮零注入、零训练、零连板、零刷机。** 所有正式注入/训练命令只写在卡里，未执行。
> 配套脚本：`.workbuddy/scripts/microduck-training/preview_routeA_inject_20261217.sh`（默认 dry-run）。

## 0. 为什么用 throwaway 副本，而不是直接注到某个克隆

盘点发现（11:56 一手 git 核查）：

| 候选 | remote | HEAD | dirty | 判断 |
|---|---|---|---|---|
| `microduck_rl-develop` | chenshiyilisha fork | ac86f98 | **~25 files**（11:56 盘点 25 / 11:57 复测 26） | ✗ 有未提交改动，注入+回滚会丢东西 |
| `hd1910m/microduck_rl` | chenshiyilisha fork | ac86f98 | **~25 files** | ✗ 同上 |
| `official-microduck_rl-20261216` | **pollen 官方** | 5cb94ac | **0（clean）** | ✓ 唯一干净、且是 DuckBuddy README 指定上游 |

**决定**：即使 official 干净，也不直接注它——而是先 `cp -r` 出一个 throwaway 副本
`microduck-software/.upstream/duckbuddy-inject-throwaway/`（43M，路径空闲，磁盘 740G 可用），
**在副本上注入**。回滚 = 删副本，官方克隆与 s22 用的 `mr65d-src` 全程不动。

## 1. 注入前置验证（本轮已跑通，只 --dry-run）

`install_into_mjlab.py` 要求 4 个前置路径，official 全 OK：
`src/mjlab_microduck`、`robot/microduck`、`tasks/mdp.py`、`tasks/__init__.py`。
对该克隆跑 `--dry-run` 已通过（rc=0，12 步计划全打印），dry-run 后仍 **0 dirty（零落盘）**。

## 2. 命令卡（按序，正式执行需用户拍板后逐条手动）

```bash
R=/e/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15
SW="$R/microduck-software"
DUCK="$R/.upstream/DuckBuddy"
PY="$SW/.venv-mjlab/Scripts/python.exe"
SRC="$SW/.upstream/official-microduck_rl-20261216"
T="$SW/.upstream/duckbuddy-inject-throwaway"   # throwaway 目标

# ── 步骤 0：预演（本轮已跑，安全，零落盘）─────────────────────
"$PY" "$DUCK/training/install_into_mjlab.py" "$SRC" --dry-run

# ── 步骤 1：建 throwaway 副本（正式执行时；本轮不执行）────────
cp -r "$SRC" "$T"

# ── 步骤 2：在副本上正式注入（本轮不执行）────────────────────
"$PY" "$DUCK/training/install_into_mjlab.py" "$T"

# ── 步骤 3：验证 10 个 DuckBuddy 任务注册成功（本轮不执行）────
cd "$T" && PYTHONPATH="$T/src" "$PY" -c '
import mjlab_microduck
from mjlab.tasks.registry import list_tasks
tasks = [t for t in list_tasks() if "HD1910" in t or "HL2915" in t or "hd1910" in t]
print(f"Registered {len(tasks)} DuckBuddy tasks")
for t in sorted(tasks): print(" ", t)
'
# 交叉验证（pollen 官方 12-08 一手，见散落结论固化文档 §3.3）：
# 官方用 `uv run list-envs` 查实时注册表，比静态 grep/源码字面量更准
# （长 walk 任务 ID 是 .replace() 动态注册，grep 搜不到）。注入后可用它复核
# 上述 list_tasks() 结果；本机若无 uv，仍以 list_tasks() 为准。

# ── 步骤 4：冒烟（64 env × 5 iter，本轮不执行）────────────────
cd "$T" && PYTHONPATH="$T/src" "$SW/.venv-mjlab/Scripts/train.exe" \
  Mjlab-HD1910-M6-sitstand-MicroDuck \
  --env.scene.num-envs 64 --agent.max_iterations 5 --agent.run-name smoke-routeA

# ── 步骤 5：回滚（若注入出错；删 throwaway 即可，官方克隆无损）──
rm -rf "$T"    # 仅删 throwaway 副本，不动 official / mr65d-src / venv
```

## 3. 注入会改动什么（install_into_mjlab.py 实测 12 步）

- 新增 actuator：`bam/hl2915.py`、`bam/hd1910.py` → `actuator/`
- 新增常量：`hl2915_constants.py`、`hd1910_constants.py` → `robot/`
- 新建质量缩放 MJCF 目录：`robot/microduck_hl2915/`（850g）、`robot/microduck_hd1910/`（806g）+ BAM m4 json
- 新增任务：`tasks/hl2915.py`、`tasks/r16_skills/`（整套配方）
- **patch** `tasks/mdp.py`（+ `lateral_window_velocity_tracking`）、`tasks/__init__.py`（+ import hl2915）
- 全部发生在 throwaway 副本内 → `rm -rf $T` 即完整回滚。

## 4. 正式执行前置门（逐条过，缺一不做）

1. **GPU**：s22 完成/停止（当前仍占卡，11:49 实测 3857MiB）。
2. **同源栈拍板**：用户确认走路线 A（本文默认假设，但未替你决定）。
3. **throwaway 副本就位**：`cp -r` 完成、路径 correct。
4. **注入预演通过**：步骤 0 已在本轮验证 rc=0。
5. **注入后 10 任务验证**：步骤 3 输出 ≥10 个 HD1910/HL2915 任务。
6. **冒烟通过**：步骤 4 的 64×5 跑通无异常。
7. **导出契约**：`obs[1,61]→actions[1,14]` 与真机核对。
8. **真机几何核对**：806g/HOME/限位与本机 fanhao 板一致——离线不可闭环。

## 4.5 实际执行状态（2026-12-17 12:00 "继续"授权后）

- **步骤 1（`--copy`）已执行**：throwaway 副本已建
  （`microduck-software/.upstream/duckbuddy-inject-throwaway`），20 tasks、未注入；
  官方 SRC 原件 dirty=0、s22 栈与 venv 未碰。`COPY_RC=0`。
- **步骤 2（`--inject`）被安全门 BLOCKED**：`gpu_busy()` 检出 s22 占卡（GPU 3857MiB / 60%，
  ckpt 已到 `model_1500.pt`、远未到 5000）→ `INJECT_RC=3`，**未绕过**。
  throwaway 仍 20 tasks、无 `r16_skills`、无 `inject-real.log`——**注入零发生**。
- **下一步**：等 s22 腾卡（GPU <1024MiB）后，直接
  `bash preview_routeA_inject_20261217.sh --inject`（throwaway 已就绪，无需再 copy）；
  脚本会自动跑注入 + `list_tasks()` 验 10 任务。冒烟/正式训练 **仍未启动**。

### 4.6 后台守望（2026-12-17 12:04 启动，"继续"授权）

用户授权后已启动后台守望脚本
`.workbuddy/scripts/microduck-training/watch_s22_then_inject_20261217.sh`，
代替人工盯卡。机制与边界：

- **触发条件（全满足才 inject）**：GPU 显存连续 3 次（间隔 90s，≈4.5min）<1024MiB
  + s22 ckpt mtime 停止增长（证明确实训完，非瞬时空闲）→ 自动调用
  `preview_routeA_inject_20261217.sh --inject`（其 `gpu_busy()` 门再挡一次）。
- **fail-safe**：显存读不到/非数字 → 当作占用不触发；最长守望 6h 后超时退出。
- **幂等**：throwaway 已注入或存在完成标记 `watch-inject-done.json` → 直接退出，不重复注入。
- **只做注入+验 10 任务**：不冒烟、不训练、不连板、不刷机、不碰 venv/s22 栈。
- 日志 `.workbuddy/evidence/skill-retrain-20261217/watch-s22-inject.log`；
  完成写 `watch-inject-done.json`。自检已验证占卡时 `low=0` 不误触发、零注入零训练。
- **停止守望**：用任务停止机制终止后台任务，或触发后自然结束。

## 5. 诚实边界

- 本卡是**可预演命令清单**，不是执行报告：8 条命令里只有步骤 0（dry-run）本轮实际跑过；
  步骤 1–5 **全是待执行**，需用户拍板 + 前置门全过。
- 注入不改真机、不改 venv、不改 s22 栈——只在 throwaway 副本内动文件。
- `ship_verdict=NOT_SHIPPABLE` 不变；补训出模型也不等于可上线，真机硬门照旧。
