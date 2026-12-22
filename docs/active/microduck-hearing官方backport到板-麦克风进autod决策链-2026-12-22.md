# MicroDuck：官方 hearing 链路 backport 到板（麦克风进 autod 决策链）

日期：2026-12-22 21:0x（GMT+8）
用户令："按照官方的来更新到板子上" + "板子上如果有东西版本过低就更新到新版"。

## 结论（一句话）
把官方 v60 的 `robot.state.hearing` 计数（petting / noises / voices）backport 到板上 v40 robotd，刷板后字段出现、计数随声音递增，板上现成的 autod brain 现在能读到麦克风事件——官方那条"麦克风→自主决策"链路的最后缺口补上了。

## 1. 为什么之前没进协同（三层真相，逐层翻案）
| 层级 | 之前判断 | 一手真相 |
|---|---|---|
| 驱动/独占 | "麦克风被 robotd 独占，重复开流会冲突" | 错。`/etc/asound.conf` 的 `md_mic_shared = plug→dsnoop`（多客户端共享），第二路 arecord 实测共存（见感知环 v3 文档） |
| 消费者 | "事件没暴露成 RPC" | 部分对。pet-detect worker 已在产生 SoundEvent，但 robotd 主循环只 `tracing::debug!` 打日志，没计数、没写 state |
| 版本差 | 未识别 | **根因**：板上 robotd `API_VERSION=40`，官方 hearing 是 v60 引入；板上 autod（本地编译，brain.rs 与官方逐字相同）期待 `state.hearing`，但板上 state 帧无此字段（订阅 5 帧确认 `has_hearing_key=false`） |

## 2. 官方完整实现（一手，逐行追链）
`pollen-main`（pollen 主线 v60）：
- `duck-ipc-proto/src/lib.rs:5548` RobotState 加 `hearing: Option<HearingState>`（serde default，v37 老帧也能解析）
- `:5563` `HearingState { petting: bool, noises: u32, voices: u32 }`——** noises/voices 是计数器不是标志**（订阅者降到 5Hz 或丢帧仍能看到事件），且**包含鸭子自己的声音**（区分是消费者的事）
- `robotd/src/main.rs:2723` `let mut hearing = HearingState::default()`
- `:3298` petting level = `PettingEvent::Start`；`:3306-3310` `SoundEvent::Noise/Voice → wrapping_add(1)`
- `:4732` `hearing: pet.as_ref().map(|_| hearing)` 写入 state
- 消费端 `official-autod-main/src/main.rs:805-817` 对计数做**边沿差分**（计数变了 → `Heard::Noise/Voice`），`brain.rs:886-910`：`Voice`→警觉竖头+0.35-0.8s 后 quack 回应+4s 冷却；`Noise`→打盹时抬头；`petting`→melt/wiggle/sleepy

## 3. 本板改动（5 处纯增量，pet worker 零改动）
板上副本 `.workbuddy/evidence/b-v60-mouth-family-20261222`（就是 18:00 刷的 mouth-family 固件源码）。**pet-detect worker 已完整产生 SoundEvent + try_recv_sound + SoundSentry**，所以只改主循环：
1. `duck-ipc-proto/src/lib.rs`：RobotState 加 hearing 字段 + 新增 HearingState 结构（逐字照抄官方注释）+ a_state 测试构造补 hearing:None + 新增官方同款单测
2. `robotd/src/main.rs`：加 `let mut hearing`、`try_recv_event` 里 petting level、`try_recv_sound` 里 noises/voices 计数（保留原 debug 日志）、RobotState 构造写入

**跨机型护栏**：hearing 是 RPC 协议字段/计数逻辑，不是舵机数值/权重，不涉 XL330 硬件参数，错误52 不适用。

## 4. 编译验证（全绿）
- 环境：WSL MicroDuckUbuntu（宿主 Windows 的 MSVC 缺 link.exe / GNU dlltool 在 MSYS 下失效，查资料改用 `CARGO_ZIGBUILD_ZIG_PATH` 指向原生 Linux zig）。脚本 `.workbuddy/evidence/_ssh_helper/build_hearing_firmware_wsl.sh`
- `cargo test -p duck-ipc-proto --lib`：55 passed / 0 failed（含新增 hearing 单测）
- `cargo check -p robotd`：零错误
- `cargo test -p duck-control --lib`：失败集 5 个与基线逐一相同（4 deployment 缺 ONNX fixture + 1 nonfive），零回归
- 交叉编译 `BUILD_RC=0`，aarch64 ELF（e_machine=183），sha256 `2193400d…`，内嵌 hearing/noises/voices/petting 字节串
- 证据 `.workbuddy/evidence/hearing_backport_offline_build-20261222.json`

**踩坑（查资料解决）**：宿主 Windows 侧 cargo 链接全失败（MSVC 无 link.exe、GNU dlltool CreateProcess 失败）；查资料确认 WSL 有完整工具链 + `CARGO_ZIGBUILD_ZIG_PATH` 指定原生 Linux zig（`/root/.local/bin/zig`），不用 Windows .exe（后者把 `/root/...` 误解释成 `E:\root\...`）。

## 5. 刷板 + 真机验证（全绿）
- 回滚点：本地 `robotd.before-hearing-20261222`(sha 2867fa5e) + 板上 `/opt/robot/fanhao/robotd.original`
- 流程：verify sha → stop robotd → install -o root -g root -m 755 → start → 轮询 active → 回读 `/proc/pid/exe` sha = `2193400d…`（与新固件一致）
- **字段出现**：`robot.state` 帧 `hearing: {"noises":0,"petting":false,"voices":0}`、`has_hearing_key=true`
- **计数递增**：`robotctl quack`（鸭子自己叫，官方注释明确计数包含自己的声音）后 `noises 0→1`，`COUNT_MOVED=true`，`VERDICT=PASS`
- autod 重启后正常 subscribe，无 hearing 解析错误
- 物理态 FALLEN/held/deadman/kp=-（未上力），重启未触发意外物理起身

## 6. 边界与后续（诚实）
- **已闭合**：固件刷板 + 字段暴露 + 计数递增 + autod 能读。
- **UNVERIFIED**：autod 的 Voice→回应、Noise→惊动、petting→melt 高阶行为需物理门开（上力/扶正）后真机验证；当前 FALLEN 未上力不触发。`ship_verdict=NOT_SHIPPABLE` 不变。
- **发现一个独立问题（非本次引入，未修）**：autod 日志报 `refused unknown field client, expected api_version` + `robotd predates v60 api=0`——板上 autod（本地编译）的 HelloParams 发 `client` 字段，板上 robotd proto 只有 `api_version`，hello 被拒。刷机前就存在（20:00:05 同样报）。这是 autod 比 robotd 新（client 字段）而非过低，且**不影响 hearing**（subscribe 流读，不依赖 hello api）。与本次目标无关，登记为独立后续项，不混入本次提交。
- 全程零物理起身 intent、零碰训练（PID1396 在跑）。

## 7. 防错登记
- **错误71**：Windows 宿主 cargo 链接失败（MSVC 缺 link.exe / GNU dlltool MSYS 路径失效）时，不要反复试 host linker——查资料确认项目有 WSL 工具链，用 `CARGO_ZIGBUILD_ZIG_PATH` 指向 WSL 原生 Linux zig。用 Windows .exe zig 会把 `/root/...` 误解释成 `E:\root\...`（缓存路径混淆）。
- **错误72**：判"autod 是否读到新字段"别只看 hello/api_version 握手（可能报 predates v60）——要直接订阅 `robot.subscribe` 的 state 帧验字段 + 制造声音验计数递增。握手失败只影响 pad takeover 可见性，不代表 state 流字段不可用。
