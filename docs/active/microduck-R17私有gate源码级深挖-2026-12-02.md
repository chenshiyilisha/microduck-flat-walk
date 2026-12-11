# R17 四条私有 gate：源码级深挖与持续多轮错误结论的纠正（2026-12-02）

_结论先行：此前「R17 gate 源码不可得，只能在官方源码 grep 零命中」是**漏搜**造成的错误结论。源码一直在项目内 `microduck-software/.upstream/kissqy-firmware/`，四条 gate 的实现和阈值可读。但它是 kissqy **control.43**，不是板上 fanhao **control.48**——语义权威升级，行为权威仍待板上确认。_

## 1. 来源与版本边界（硬判据，先定端）

| 项 | 值 | 出处 |
|---|---|---|
| 源码位置 | `microduck-software/.upstream/kissqy-firmware/microduck-hd1910/firmware/` | 项目内既有（11-20 拉取） |
| git HEAD | `c32a65cec36eb0e54410955758c5e4235d3656ad` | `git rev-parse HEAD` |
| 版本 | kissqy **control.43**，`service_build=1fa8438-feetech-ft6-control.43` | `R17-SOURCE-MANIFEST.json:4-5` |
| 官方基线 | `1fa84386f07884e27866411bc1ba166977bced95`（与我们锁的 fork 同一 commit） | manifest `:6` |
| API version | **40** | manifest `:7` |
| 完整性 | 每个源文件带 sha256（manifest `native_source_sha256`，194 条） | manifest `:8-195` |
| `hardware_verified_in_publication` | **false** | manifest `:198`（作者自己声明未做硬件验收） |
| 板上实际版本 | fanhao **control.48**（`replica-imu-verify-control.48`，runtime `0791fcd…`） | `docs/active/microduck-主程序切换fanhao-control48-2026-12-01.md:17,29,67` |
| gate 文本一致 | 4/4 与板载实测报错逐字一致 | `microduck-software/.upstream/replica/踩坑记录.md:400,503,505` 等 |

**边界**：control.43 与 control.48 差 5 个小版本、API 40 与板上 API 未读。
判据语义/阈值按 control.43 一手引用；**不能**宣称 control.48 必然相同。
上板第一动作仍是读板上 `[safety]` 与 `home_start` 实际字段确认。

## 2. 为什么要纠正：此前错在哪

之前多轮文档写「R17 四条报错在 fanhao 与官方两版源码 grep 零命中 ⇒ 定制层私有 gate 不可得」。
**事实**：只在 `.upstream/fanhao-master-20261202/` 与 `.upstream/firmware-deep-dive-20261202/pollen-*/` 搜过，
没有搜 `microduck-software/.upstream/kissqy-firmware/`（11-20 就已落在项目内）。
这是「查全 > 查到」条款的又一次命中：**结论必须逐项重派生，不能因为两处没有就下全局否定**。

## 3. 四条 gate 的源码级判据（control.43 一手）

### 3.1 `R17 policy start refused` — 两处触发点，同一个 `home_start` guard

源码：`robotd/src/home_start.rs`（336 行，全文可读）+ `robotd/src/main.rs:3475-3511`、`:5690-5720`。

`Guard::observe` 的拒绝链（`home_start.rs:100-140`），**按短路顺序**：

1. `!home_phase` → 「尚未完成回 HOME，或正在卸力 / 关机」
   - `home_phase = bringup==Ready && !in_limp_fall && !powered_off`（`main.rs:3481`）
2. 传感器缺失或 `!all_joints_fresh` → 「舵机反馈不完整或不新鲜」
3. `!imu_ready` → 「IMU 安装方向未确认或姿态尚未就绪」
   - `imu_ready = imu_warm && d.imu_mount_verified && d.imu_ready`（`main.rs:3487-3489`）
4. `!torque_confirmed` → 「尚未确认所有关节已上力」
   - `torque_confirmed = d.torque_state_confirmed==Some(true) && !d.joints_held`（`main.rs:3489-3491`）
5. 14 槽关节误差 > **5°** → 「关节实际位置尚未到 HOME（允许误差 5°）」
6. 倾角 > **10°** → 「机身未直立（倾斜超过 10° 或 IMU 无效）」

稳定条件：`ready = reason==None && stable_samples>=3`，`STABLE_SAMPLES=3`，
`MAX_AGE=80ms`（超过 80ms 断档则 stable 归零；`home_start.rs:5-7,141-158`）。
关节误差**排除 `MOUTH_INDEX`**（嘴不参与 HOME 判定，`home_start.rs:100-109`）。
倾角算法：`acos(-z/norm)`，`norm∈(0.5,1.5)` 才算有效（`home_start.rs:115-119`）。

**关键语义纠正（源码级）**：
- `enable` 的 `accepted:true` 并不表示进入保持。IPC 里若 gate 拒绝且是 **Start(toggle)**，
  代码会 `intents.request_init()` 并回 `accepted:true`，reason 是
  「正在回 HOME，策略保持关闭；到位后再次按 Start 进入保持」（`main.rs:5700-5712`）。
  这就是之前观察到的「`accepted:true` 却没站立」的直接源码解释，不再是推断。
- 更狠的一条：推理前 guard 再查一次 `check_edge`，拒绝是**最终**的——
  「becoming HOME later cannot start it」（`main.rs:3502-3509`，测试 `home_start.rs:299-318`）。
  即：**拒绝后姿态变好不会自动重放**，必须重新按键。这解释了为什么扶正/重校后要再按一次 Start。
- 文档注释明确：这个 guard **不 gate 已在运行的 policy**（包括官方 fall recovery），
  `home_start.rs:1-2`；LB 起身走另一条 `recovery_refusal`，不需要 upright HOME。

### 3.2 `limits exclude official home angle {}` — 静态配置 gate

源码：`duck-control/src/feetech.rs:888-898`。
条件是 `min_rad/max_rad` 都有限、`min<max`，且**官方 HOME 角必须落在 `[min,max]` 闭区间内**：
```rust
if !(min..=max).contains(&crate::deployment::home()[i]) {
    return Err(format!("{}: limits exclude official home angle {}", joint.name, home[i]));
}
```
同函数还有两条相邻 gate：`calibrated limits cross the single-turn encoder boundary`
（raw_position 越出 0..4095，`feetech.rs:882-889`）与 `complete finite min_rad/max_rad required`。

**对执行单的直接后果**：重校写 TOML 的 `min_rad/max_rad` 时，
不能只包住当前姿态；必须包住**官方 HOME 角**（`deployment::home()`）。
我们此前记的「限位包住 HOME、raw 不跨圈」（`commit.py:44` 口径）在这里得到源码印证。

### 3.3 `calculated zero is outside 0..4095` — 标定反算 gate

源码：`robotd/src/feetech_commissioning.rs:335-365`。
```
zero = feedback.position_raw − direction × angle_deg / 360 × 4096
若 zero ∉ [0,4095] → 拒绝
```
并且前置要求 `direction∈{-1,+1}`、`min<max` 有限且 `angle_deg∈(min,max)`。
**这正面推翻了此前「15 关节 HOME raw 反解全在 0..4095、越界的是回绕观测 raw」里暗含的乐观**——
越界不是「无所谓」，是commissioning 会**直接拒绝写入**。走 fold 基准 0x0B 路径正是为了避开这一步。

### 3.4 `temporary P/D readback mismatch; torque-on refused` — 写增益后回读 gate

源码：`duck-control/src/hd1910.rs:183-197`（`verify_gains`）。
写固定设置后，**同步读寄存器 50（P）**并比对每一行期望值；不一致就拒绝上力。
`write_fixed_settings` 写寄存器 51（D=0）与 48（转矩上限 1000），
并明确「preserve_register_41_never_written」（`hd1910.rs:176-192`）。
对应板载记录 `踩坑记录.md:503-505`：servo-web 已上力时 P/D 是 32/40，R17 期望 5/20，
所以拒绝；正解是先 `robot.relax` 再 `robot.init`。
**这条直接印证执行单的「先卸力、回读 reg40 确认真关」硬前置**。

## 4. 与已落地判据的关系（哪些要改，哪些不动）

- 五项判据 F1–F5 **不改**：`fallen` 在 R17 里是 `in_limp_fall` 观测/恢复分支，不再是 enable 前置；
  5°/10°/3帧属于 `home_start` gate，与 F5 的 0.07 rad 跟随阈值是两个不同环节。
- 执行单 §8 的「不绿不开 enable」**加强**：加读板载 `home_start` report 的
  `ready/reason/stable_samples/max_joint_error_deg/tilt_deg` 字段（若 control.48 保留该 wire）。
- .mem/MEMORY 里「R17 gate 不可得」的表述**撤销**，改为本节版本边界。

## 5. 未闭合（必须写清）

- control.48 是否保留同样的 `home_start` 判据与字段：**源码级已证相同**（12-02 续轮）——
  control.48 真源码可得（`kissqy/Microduck-kissqy@0791fcd`，存
  `.upstream/control48-source-20261202/`），阈值 5/10/3/80ms/排除嘴与 control.43
  逐字相同；仅 `tilt_deg` 抽成 pub fn（纯重构）。板上运行时是否按此执行仍 UNVERIFIED，
  由 `md_confirm_gate_thresholds.py` 的 sha256/grep 补。详见
  `docs/active/microduck-control48真源码核对-阈值同源与verify-imu分支-2026-12-02.md`。
- 板上 `[safety]` 是否配 `fall_limp/fall_recover`：**UNVERIFIED**。**末轮更正（同日）**：这两个键在官方与 control.48 源码中均已删除/根本不存在，禁止再拿它们当查询目标；实际安全键是 `limp_fall`（默认 false）、`battery_empty_shutdown`（默认 true）以及 `fall_gravity_z`/`fall_debounce_ms`/`limp_fall_*`（control48 `deploy/robotd.toml:252-327`；官方 `docs/design/robotd-design.md:542-544,581`）。板上这些实际键的值仍 **UNVERIFIED**。
- 三条额外 gate 在 control.48 的阈值是否变化：**UNVERIFIED**。
- 解决方式（12-02 后续纠正）：**`robotctl monitor --json` 不含 gate 条件字段**
  （wire 只有 `policy/safety/joints/targets`，`duck-ipc-proto/src/lib.rs:3735-3742`），
  不能用来判 gate。必须走 Unix socket `/run/robotd.sock` 只读发
  `robot.busStatus`（`microduck-helper:119,255-270`），其 `native` 才含
  `all_joints_fresh` / `imu_ready` / `imu_mount_verified` /
  `torque_state_confirmed` / `held_joint_ids`（`feetech_snapshot.rs:17-25,99-118`）。
  工具：`md_capture_busstatus.py` + `md_gate_forensics.py --from-busstatus`，
  详见 `docs/active/microduck-gate观测面深挖-busStatus与monitor字段边界-2026-12-02.md`。
- 另有两点语义纠正：`home_phase` 是 **bringup 阶段标志**而非"姿态到位"
  （`main.rs:3481`）；`imu_mount_verified` 只能靠 `verify-imu --confirmed` 显式置位
  （`feetech_commissioning.rs:592-611`），样机继承的 `true` 不等于本机已确认。

## 6. control.48 阈值上板确认（2026-12-02 追加）

此前「control.48 阈值 UNVERIFIED」一直挂着；这轮把它拆成可证与不可证两部分，
并落成只读工具，避免上板时现编命令。

**关键洞察**：阈值常量 `MAX_JOINT_ERROR_DEG=5.0` / `MAX_TILT_DEG=10.0` /
`STABLE_SAMPLES=3` 虽然是编译期常量（`home_start.rs:7-10`），但**数字内嵌在 reason
文本里**（`home_start.rs:131,133,162`）。所以上板对二进制 `grep -aF` 能直接确认
这三个数值是否写进了 control.48，不必反汇编、不必实测触发。

| 项 | 上板可证性 | 依据 |
|---|---|---|
| 关节误差 **5°** | ✅ `grep -aF '允许误差 5°'` | reason 字符串含数字（home_start.rs:131） |
| 倾斜 **10°** | ✅ `grep -aF '倾斜超过 10°'` | 同上 :133 |
| 连续 **3 帧** | ✅ `grep -aF '连续 3 帧'` | 同上 :162 |
| 四条 gate 报错文本 | ✅ 存在性可证 | 编译进二进制 |
| 二进制身份 | ✅ `sha256sum` 以 `e5ff7fb4` 开头 + `deployment-info=...control.48` | 切换记录 |
| **80ms 新鲜度** | ❌ 只能 UNVERIFIED | `Duration::from_millis(80)` 是纯常量，文本不含数字 |
| **排除嘴 MOUTH_INDEX=9** | ❌ 只能 UNVERIFIED | 编译常量，无文本 |
| 短路顺序 / stable 累加算法 | ❌ 只能 UNVERIFIED | 无文本 |

**只读工具**：`md_confirm_gate_thresholds.py`
- 口令 stdin 一次读入；SSH 指纹锚定 `SHA256:lIO0pfUc…`；只读 `grep -aF` /
  `sha256sum` / `<robotd> deployment-info`，不写寄存器、不重启服务。
- 三项阈值文本 + 四条 gate 全命中且身份 MATCH → `THRESHOLDS_CONFIRMED` rc=0；
  任一改坏 → `MISMATCH` rc=2；缺字段 → `UNVERIFIED` rc=3；指纹不符 rc=4。
- `--check-dump <file>` 可离线回放上板抓的 dump；15/15 自检含 5 个负对照
  （4°/11°/2帧/缺 gate/垃圾文本），CLI 三场景真跑过（rc=0/2/3）。
- 已纳入 `selftest_all.sh`（工具判据 177→192）。

**版本边界不越线**：文本命中只证明「control.48 二进制里内嵌了这些数值」，
不证明运行时一定按此执行。80ms/排除嘴/算法三项仍需上板实测触发 gate 才能确认。
`ship_verdict` 不因文本命中而翻。

## 7. 交付边界

本轮只新增文档与离线判据工具；未连板、未写寄存器、未重烧、未 `git add`；
基线锚点未改。`ship_verdict=NOT_SHIPPABLE` 不变。
