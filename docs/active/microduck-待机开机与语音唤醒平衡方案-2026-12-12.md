# MicroDuck 待机开机 + 语音唤醒 + 最省电：平衡方案（2026-12-12）

_用户诉求："加一个待机开机功能" → 选 2/3/4（软件待机状态机 + 唤醒提示音 + 语音唤醒）→ "真机没有开关硬件，怎么做比较合适" → "待机时需要最省电" → "语音唤醒也需要，取一个平衡，多查查资料" → "举一反三，加进项目级规范"。_
_本轮：纯离线架构判据 + 板级只读探针 + 一手查证；零刷机、零 intent、零上力、零站立。_

## 1 核心矛盾（先讲清楚才能平衡）
**最省电 与 语音唤醒 在物理上互斥。** 语音唤醒要求 mic + CPU 常开跑 KWS；论文实测光"采集 + 特征提取"就占整条链路能耗的 60–85%（arXiv 2201.03386：数据采集与预处理曾占 85%，优化后仍 16%）。真正最省电是让 SoC 睡下去、关掉一切常驻。二者只能靠**分层 + 两级唤醒**取平衡，不能做成单一模式。

## 2 板级只读实测（决定可行性，证据已落盘）
| 能力 | 实测 | 判定 |
|---|---|---|
| 系统 suspend | `/sys/power/state = freeze mem` | 支持 suspend-to-RAM，不支持 hibernate |
| RTC 闹钟 | `rtc0 = rk808-rtc`，`wakealarm` 节点存在、当前空 | 定时唤醒硬件基础在 |
| RTC 中断 | `rk817 ... RTC alarm`（计数 0） | 唤醒通道在，从未用过 |
| 电源按键 | `rk805 pwrkey` input 节点存在 | 有 PMIC 输入，但**无物理按钮**（用户所说属实） |
| 声卡 | `arecord -l`: card 1 `aic3104` capture | mic 可用 |
| onnxruntime | `/usr/local/lib/libonnxruntime.so.1.28.0` 等 | KWS 推理运行时在 |
| 现成 mic 管线 | `mediad.service` active；`pet-detect` 有 arecord→SoundSentry→CNN | 两级唤醒的一级检测器原型现成 |
| `pet-detect.service` | **inactive/dead** | 现在无常驻监听在耗电 |
| 站立现状 | healthy=true，torque off、homed=false、零位未校准 | 唤醒后站立仍受物理门约束 |

证据：`.workbuddy/evidence/standby-wake-probe-20261212.json`、`mic-standby-reuse-probe-20261212.json`。

## 3 一手来源（均查证 2026-12-12）
- **sherpa-onnx README**：支持 Keyword spotting、VAD(silero-vad)、arm64/aarch64 Linux、Rockchip NPU(RKNN)、Rust/C/C++ API；设备列表含 RK3588。`github.com/k2-fsa/sherpa-onnx`
- **KWS 模型清单**：`sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20.tar.bz2` sha256 `68447f4f…`（kws-models release 的 checksum.txt 一手）。
- **openWakeWord README**：80ms 帧处理、Silero VAD 门控、Linux arm64 Speex 降噪；代码 Apache-2.0，但预训练模型 CC BY-NC-SA 4.0（非商业）。`github.com/dscripka/openWakeWord`
- **Linux `Documentation/rtc.txt`**：`/sys/class/rtc/rtcN/wakealarm` 一次性唤醒，可写相对 `+秒数`，可把系统从低功耗睡态唤醒。`kernel.org`
- **systemd-sleep.conf**：suspend/hibernate 语义对应内核 freeze/standby/suspend/disk。`freedesktop.org`
- **arXiv 2201.03386 / 2103.04792**：always-on KWS 能耗大头在采集+特征；ULP wake-up sensor 靠 <1% duty cycle 把功耗降百倍。
- **许可证（2026-12-12 复核更新）**：sherpa-onnx 代码 Apache-2.0（官方 issue #570 确认）；KWS 权重许可证此前标 UNRESOLVED，但一手 API 复核已澄清：`#3760` 于 2026-08-10 关闭并指向 `#3802`；模型作者 pkufool 于 2026-10-08 写明 "I updated the license in modelscope repo (Apache 2.0)."，维护者 csukuangfj 于 2026-10-26 确认 "So both KWS models mentioned in the PR title use Apache 2.0."；ModelScope API `License="Apache License 2.0"` 且 README front matter 一致。**结论：权重/仓库 Apache-2.0 已澄清**；唯一保留 caveat 是 `tokens.txt`/`en.phone` 逐文件归属追问（#3802 末条 2026-12-12）尚无单独答复，商用留档时需保留该边界。详见 `md_kws_license_judge.py` 与证据 `kws-license-judge-20261212.json`。

## 4 推荐方案：两级待机 + 两级唤醒（平衡解）
### 4.1 四档权衡
| 档 | 做法 | 唤醒 | 代价 |
|---|---|---|---|
| 系统休眠 | mem suspend + RTC 闹钟 | RTC 定时 | 最省电，秒级延迟，网络断，resume 后总线要重初始化 |
| 软件待机 | 舵机断力 + 控制环降频，SoC 不睡 | 网络/RPC | 毫秒级，SoC 仍供电 |
| 常驻听声 | pet-detect 常驻听拍手/抚摸 | 声音事件 | 中等耗电 |
| 常开语音 | mic + KWS 常开 | 随叫随到 | 最费电 |

### 4.2 平衡解 = 两级唤醒（本轮固化的架构）
```
一级门控 = SoundSentry RMS 能量（板上现成，无 ML，安静时零推理）
    ↓ 仅在有声时放行
二级 KWS = sherpa-onnx zh-en 3M（只在门控命中后推理）
    ↓ 命中唤醒词
唤醒 → SoundTag::Greet 提示音（现成，无新音频）
```
- 一级检测器**现成**：`pet-detect/src/worker.rs` 的 `SoundSentry` 就是 RMS 包络 + 自适应底噪门控，源码原话"This is what decides whether the classifier runs at all"，安静时 `if !audible && !self.is_petting { continue; }` 跳过 mel + CNN。省电核心已验证在板。
- 音频前端参数（源锚）：`SENTRY_FRAME=512`（32ms@16kHz）、`SAMPLE_RATE=16000`、`WINDOW_SAMPLES=16240`（1.015s）、`AUDIBLE_HOLD_FRAMES=ceil(16240/512)=32`（覆盖一个完整窗口）。
- 三模式：
  - **ECO**：仅一级门控 + 网络/RTC 唤醒，零语音（相对耗电 1）
  - **BALANCED**（推荐）：门控命中才跑 KWS，两级（相对耗电 2）
  - **ALERT**：KWS 常开，随叫随到（相对耗电 4）

## 5 判据工具（本轮落地）
`md_standby_wake_balance_judge.py`（离线，零板写）：
- 源锚：`worker.rs sha e4c50deb…`（4 片段）+ `lib.rs sha fb8419b2…`（3 片段）全命中；
- 11/11 真值表（含 ECO 不语音唤醒、BALANCED 安静零 KWS、ALERT 常开等负对照）；
- 自检 12/12，真判 `STANDBY_BALANCE_OK`；
- 诚实标注 `OFFLINE_ARCHITECTURE_JUDGE_NOT_FLASHED`：KWS 模型已离线克隆且许可证 Apache-2.0 已澄清，但声学唤醒未测、suspend 后 SoC 停摆无法跑 KWS（故语音唤醒只在浅待机成立）、唤醒→站立受物理门约束本轮未碰。

门禁 §4.107（+20 判据），硬编码 63→64，台账 63→64 工具 / 2429→2449 判据；一致性 `tools=64 criteria=2449 findings=[]` + 证据自洽 files=311 + 台账自检 26/26 全绿；**全量门禁 rc=0 / ALL_SELFTESTS_PASS（2449 工具判据）**，无 FAIL。2026-12-12 续轮追加 §4.108（+19），硬编码 64→65，台账 64→65 工具 / 2449→2468 判据，全量仍 rc=0。

## 6 举一反三（已固化进项目级规范）
从"待机开机"这一个点，同构推广到一整类**"事件驱动、默认静默、门控后才动作"**的功能范式，并写进 `.workbuddy/memory/MEMORY.md` 操作准则作为长期方法：
1. **先找板上现成门控**：任何"要不要常驻"的功能，先查是否已有 SoundSentry 式能量/状态门控可复用，避免从零造常驻。
2. **分层优于单一模式**：省电↔体验冲突时，做 ECO/BALANCED/ALERT 多模式 + 真值表，让用户选，不替用户拍板。
3. **许可证是一等公民**：开源模型/音效落地前先查权重许可证而非只看代码许可证；争议项写入判据边界，不静默落地。
4. **物理门分离**：软件唤醒提示音与"站起来"分开判据；后者受 homed/零位/上力约束，不因"唤醒成功"就放行。
5. **一手查证闭环**：每条来源带 URL + 查证日期 + 可用性边界；二手引用（issue comment）明确标注为非定论。

## 7 诚实边界与下一步
- 本轮**没有**改固件、没刷机、没下载 KWS 模型、没发 intent、没上力、没站立；
- 语音唤醒的"能听懂唤醒词"仍 UNVERIFIED（模型未下载验证、真机声学未测）；
- KWS 模型权重/仓库 Apache-2.0 已由作者与维护者一手确认；`tokens.txt`/`en.phone` 逐文件归属追问仍 UNANSWERED，商用分发留档须保留此 caveat；
- 深待机（suspend）resume 后总线稳定性需现场验证，历史有启动 15 舵机 Sync Read 超时未决；
- `ship_verdict=NOT_SHIPPABLE` 不变。

**下一步（需用户拍板）**：① 已完成：下载并校验 zh-en 3M KWS 模型 + 澄清 Apache-2.0 许可证；② 在 pet-detect 里加二级 KWS worker（复用 SoundSentry 门控，需改固件授权）；③ 加待机/唤醒状态机 + Greet 提示音（改固件+刷机，走 F02 已验证流程，需独立授权）；④ 现场验证声学唤醒与站立物理门。每步独立授权。

## 8. 续：KWS worker 编译可行性查证（用户「没验证的部分查资料把他验证了」，2026-12-12）

刷机探查中一度出现一个**误判**：WSL 与板的 `ldconfig`/`pkg-config` 查不到 sherpa-onnx、WSL 缺 cmake/ninja/protoc，于是判断"二级 KWS worker 无法离线编译，只能先刷状态机+Greet"。用户要求把未验证部分查一手资料验证掉。查证结论——**该误判被推翻**：

- **一手来源（均 2026-12-12 查证，原始响应/源码落 `.workbuddy/evidence/sherpa-crate-probe/`）**：
  - crates.io API：`sherpa-onnx` v2.0.4（描述 "Safe Rust wrapper for sherpa-onnx speech recognition toolkit"，Apache-2.0）、`sherpa-onnx-sys` v2.0.4；
  - 下载两个 crate 解包：`sherpa-onnx-2.0.4/src/kws.rs` 提供完整 `KeywordSpotter` / `KeywordSpotterConfig`，字段含 `keywords_file` / `keywords_buf`（印证 KWS 不需外部 lexicon）；
  - `sherpa-onnx-sys-2.0.4/build.rs`：build-dependencies 仅 `bzip2/tar/ureq/zip`，**无 cmake/protoc**；构建时从 GitHub release `v2.0.4` 自动下载预编译 `sherpa-onnx-v2.0.4-linux-aarch64-static-lib.tar.bz2`；
  - GitHub release API `v2.0.4`：该资产真实存在，size 23947180、sha256 `c0bf26fb…`，HEAD HTTP 200。
- **实测（非文档推断）**：WSL `MicroDuckUbuntu` 建最小工程 `sherpa-onnx = { version = "=2.0.4", features = ["static"] }`，`cargo check --target aarch64-unknown-linux-gnu` **成功**（4m19s），预编译 `libsherpa-onnx-core.a` / `libsherpa-onnx-c-api.a` / `libonnxruntime.a` 等 17 个 .a 落入 target/。日志与库清单落 `.workbuddy/evidence/sherpa-crate-probe/cross_check.log`、`prebuilt_libs.txt`。
- **判据固化**：`md_kws_build_feasibility_judge.py`，自检 9/9（7 类负对照：错 sha、资产缺失、KWS 锚丢失、sys 静态库锚丢失、误加 cmake 依赖、预编译库缺失、交叉编译失败），真判 **KWS_BUILD_FEASIBLE 17/17**，证据 `kws-build-feasibility-20261212.json`。门禁 §4.110（+17），§4.61 硬编码 66→67，台账 66→67 工具 / 2487→2504 判据，一致性 `tools=67 criteria=2504 gate_anchor=67 findings=[]`，全量门禁 rc=0 `ALL_SELFTESTS_PASS`。
- **方法论教训（已入项目规范）**：`ldconfig`/`pkg-config` 查不到 ≠ 不可用（Absent≠不可能）；现代 Rust crate 常自带预编译库下载（build.rs + ureq），不必本地装 cmake/protoc。遇到"缺依赖"先查 crate 的 build.rs 与 release 资产再下结论。
- **诚实边界**：**可编译 ≠ 听懂唤醒词**。本判据只证明 KWS worker 的 Rust 交叉编译链可用；真实唤醒词识别、误唤醒率、功耗仍须把 KWS 模型部署到板 + 现场人声验证。本轮未改固件、未刷机、零 intent、零上力。

**路径更新**：原 §7 的"②二级 KWS worker"从"前提未明"升级为"编译链已验证可行"，但"听懂"仍需现场；③待机状态机+Greet 仍是需独立授权的真刷机项（另见 F02 流程）。

