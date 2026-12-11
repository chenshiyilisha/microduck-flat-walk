# MicroDuck 深挖 · robotd.toml 配置冻结与板载运行时一致性（2026-12-02）

_本轮目标：用户指定「先查 robotd.toml 那处」+「把板载运行时一致那条也补上」。两条都是**源码/合约语义证据**，板上行为仍离线、0 新增。未连板、未写寄存器。_

## 1. robotd.toml 配置冻结（用户指定先查）

### 1.1 一手原文

`control48 .../firmware/deploy/robotd.toml:11-13,36-40`：
- 「It lives here, and not under /opt/robot/daemon/releases/<ver>/, on purpose: this is per-robot configuration rather than a shipped default, so it must survive an update *and* a rollback. **The installer never overwrites it.**」(`architecture.md §3`)
- 「Every value below that is commented out shows the built-in default. **LEAVE IT COMMENTED** ... install.sh copies this file to /etc/robot/robotd.toml once and **never overwrites it**, so an uncommented value is **frozen on the board forever while releases move on**. That is exactly how a fleet ended up standing at **kP 120 while the release default said 160**.」

### 1.2 结论

- **板上任何未注释键 = 现场冻结值**，release 升级/回滚都不会改它。推送定制固件后若 F4 `gain` 或 head/legs lowpass "看起来没变"，**先查 `/etc/robot/robotd.toml`，不要先怀疑推送失败**——这比 "apply rc=0 不足以证明 daemon 换了"（上一轮 N8）更隐蔽一层。
- 本模板（control48 deploy 版）只有 4 个未注释键：`port=/dev/ttyS2`、`hz=50`、`enabled=true`、`mode=walk`。gain/lowpass 等都注释着（默认值 gain=200、standing_gain_ratio=0.8、head_lowpass=0.5、legs_lowpass=0.7）。**板上实际文件 UNVERIFIED**。

### 1.3 挖到的解析陷阱（写工具时撞到并修掉）

`gain` 与 `hz` **在多个 section 同名**：
- `hz`：`[control] hz=50`（未注释）vs `[duck_detector] # hz=2.0`
- `gain`：`[policy] # gain=200` vs `[media] # gain=1.0`

若按"全局扫 key=value"取默认值（我第一版工具就犯了），会把 `policy.gain` 误判成 1.0、`control.hz` 误判成 2.0，从而把正确的板载值误报成 FROZEN_OVERRIDES。**必须带 section 解析**。已固化进工具负对照。

### 1.4 落地工具 `md_config_freeze.py`

- `--template <deploy/robotd.toml>`：报模板 active 键 + 7 个关注键的 release 默认（带 section）。
- `--diff <板回包.toml> --template <...>`：离线判板上每个未注释键，标注是否偏离 release 默认，输出 `FROZEN_OVERRIDES / ALL_DEFAULT`。
- `--capture`（板在线时）：SSH 指纹锚定 + `cat /etc/robot/robotd.toml`（只读）落盘，口令 stdin 不落盘。
- 自检 **10/10** 含同名键不串扰负对照；合成 `gain=120` 回包实跑判 `FROZEN_OVERRIDES`、release 默认显示 200，rc=0。
- 12-02 编入执行单时发现 `--capture` 误用 `username="microduck"`（工具台其余工具全为 `radxa`，上板会认证失败），已改为 `SSH_USER = "radxa"` 并加静态守卫。守卫第一版写成字符串字面量包含检查，被自身源码的同样字面量"自匹配"，改坏与恢复都红；已改为正则解析赋值，改坏 → 9/10 红、恢复 → 10/10 绿。

## 2. 板载运行时一致性（用户要求补上）

### 2.1 一手原文

- `pollen-v0.15.1-full/duck-control/src/obs.rs:1-58`：obs 是 61 维扁平数组，注释自称 "**the highest-risk code in the crate**"——错位不会产生响亮失败，而是"看起来合理却摔倒"，症状像调参/时序问题而非索引错误。`OBS_LEN=61`/`ACTION_LEN=14`，编译期 `assert!(OBS_LEN == duck_ipc_proto::POLICY_OBS_LEN)`。
  - 布局：`0..3 gyro`、`3..6 gravity`、`6..20 joint_pos−home`、`20..34 joint_vel`、`34..48 previous_action`、`48..61 command(13)`。
  - **body x/y/yaw 硬编码 0**（训练时未绑定，全零是 nominal 而非占位）；**head targets 走 command 块、不在策略输出上叠加**（重复加会让头弯两次）。
- `control48 .../duck-control/src/deployment.rs:278-284`：`schema=microduck-deployment-contract/v1`、`input_dim=61`、`output_dim=14`、`obs_normalizer=baked_in_onnx` 不全过则加载即拒。
- `duck-ipc-proto/src/lib.rs:2410-2495` `PoliciesResult`/`PolicySlot`：`path`=实际运行文件（**板载唯一权威字段**）、`origin`=official/community/local、`overridden`=配置覆盖、`error`=override 失败回退默认；`homed`（技能被拒、约1秒过期）、`sitting`（站/坐两种 init）为可选字段。
- 官方 manifest（`microduck-software/out/official_policies/manifest.json`）：`obs_len=61`、`action_len=14`、`model_api=1`、`velstand.onnx` slot=walk、`entry_pose=standing`。

### 2.2 能力边界（必须说清，不能假绿）

monitor 帧只有 `policy/safety/joints/targets`，**不含** `joint_vel[14]`、`previous_action[14]`、command 块 → **离线或仅靠 monitor 无法重建 61D 观测向量**。因此：
- 仓内只能证明**合约自洽**（manifest 61/14 与 obs.rs 编译期断言同源）；
- 板载只能证明**加载一致**（`policy list` 的 slot.path/origin 与官方 manifest 一致）；
- **"策略实际吃到的 obs 是否与训练一致"这一项对本工具恒标 `UNVERIFIED`**——需要上板 `policy list` 回读 + 站内观测录制才能闭合，源码自洽 ≠ 板载运行时一致。

### 2.3 落地工具 `md_runtime_consistency.py`

- `--manifest <官方 manifest>`：判合约自洽（`CONTRACT_OK / CONTRACT_MISMATCH`），用真实 manifest 实跑 **CONTRACT_OK**。
- `--capture --out <回包.json>`：只读抓 `robotctl policy list --json`，与工具台同源的固定指纹锚 + `radxa` 用户，口令走 stdin；空口令 CLI 实跑 rc=2（不连板）。
- `--manifest ... --policy-list <robotctl policy list --json 回包>`：判四态（`POLICY_CONSISTENT / POLICY_DISABLED / POLICY_MISMATCH / UNVERIFIED`）、walk slot 实际 path 是否 velstand、origin/overridden/error、degraded 标志；`obs_runtime_consistency` 恒 UNVERIFIED 并写明原因。
- 自检 **10/10** 含负对照（obs_len=54、walk 槽非 velstand、enabled=false、override error、空 walk slot、非 dict 回包、SSH 用户改坏）。改坏 `EXPECT_OBS=54` → 4 条变红、恢复 10/10 全绿。

## 3. 门禁与状态

- `selftest_all.sh` 工具判据 **250 → 269**（新增 2 工具，18 个；两只工具各补 1 条 SSH 通道守卫），全量 `ALL_SELFTESTS_PASS` rc=0。
- 板仍离线；未连板、未写寄存器、未重烧、未 git add；五项判据 UNVERIFIED，`ship_verdict=NOT_SHIPPABLE`。
- 上板后顺序不变：先 `policy list --json` 判四态 + `--json` 抓 config，再抓 calibration-status → fold 0x0B 重校（工具已修）→ 五项判据。新工具只增强只读判据，不改主路径。
- 12-02 已编入 `docs/active/microduck-重校零位上板执行单-2026-12-02.md` §2.3（写 0x0B 之前）、§8（F4 复核口径）与 §12（证据留存）；执行单同步修正了几处过时的自检数字。
