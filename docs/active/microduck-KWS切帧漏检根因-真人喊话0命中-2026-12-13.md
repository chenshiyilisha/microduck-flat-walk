# MicroDuck KWS 切帧漏检根因与修复（真人喊话 0 命中）

日期：2026-12-13　专家视角：栈工（音频链路/唤醒链）　性质：**一手查证 + 根因定位 + 修复上板 + 本地闭环验证；真人正对照仍 UNVERIFIED**

## 0. 触发与结论一句话
用户问"真人喊话可以试了吗"并反复强调"有问题查资料"。试了：真人喊话 45s/184 帧 **0 命中**。一手深挖定位根因——**worker live 模式每秒新建 stream、帧间无状态，多字唤醒词被 1 秒边界切碎**；已按 sherpa 官方"单 stream + 100ms 滚动喂入"修复并上板，本地 4/4 官方 wav 验证滚动逻辑不再漏词。**但修复后真人窗口仍 0 命中，真人正对照保持 UNVERIFIED**，需带麦克风能量诊断的人声复测，不假装 PASS。

## 1. 一手依据（全部 2026-12-13 查证）
| 结论 | 一手来源 | 查证内容 |
|---|---|---|
| 官方实时写法 | sherpa-onnx 官方仓库 `python-api-examples/keyword-spotter-from-microphone.py`（GitHub raw） | 循环外 `stream = create_stream()` 一次；`samples_per_read = 0.1*rate`（100ms）；循环内 `stream.accept_waveform(...)` 喂**同一 stream**；`while is_ready: decode_stream / get_result`；命中后 `reset_stream(stream)` **同一个**。官方同文件 keywords 格式注释给 pinyin 例 `x iǎo ài t óng x ué`（小爱同学）。 |
| 官方 wav 模式 | 官方 `rust-api-examples/examples/keyword_spotter.rs`（本地落盘 sha `8b5645a2…`） | 整段 `accept_waveform` + 0.5s tail padding + 循环内 decode/get_result + 命中 reset。 |
| 唤醒词读音 | 官方模型 `data/lang_phone/g2p.dict`（本地 ModelScope 克隆） | 逐字核对：小=xiǎo、鸭=yā、智=zhì、同=tóng、学=xué。 |
| 音素单元合法 | 官方 `tokens.txt`（263 token） | 自定义词 `x iǎo y ā x iǎo y ā @小鸭小鸭`、`x iǎo zh ì t óng x ué @小智同学` 每个单元都在 tokens.txt，格式与官方一致——**词表写法无错**。 |

## 2. 根因定位（本地对照实验，可复现）
- **基线（整段喂入，wav 模式）**：zh_3 命中"文森特卡索/法国"，zh_5 命中"周望军/落实"（本地 x64 worker，官方词表）。
- **对照（切成 1 秒段、每段新建 stream，模拟旧 live）**：zh_3 只剩"法国"（丢"文森特卡索"），zh_5 只剩"周望军"（丢"落实"）——**每切一次帧丢一个词**。
- 证据：`kws-framing-loss-local-20261213.json`。
- 机理：旧 worker `run_live` 每秒 `create_stream()` 开新 stream、帧间无状态，源码注释自己写着 "longer keywords need a rolling stream (documented limit)"。多字词跨过 1 秒边界后任何一段都不完整，拼不回来。官方 9 个 wav 都是 3.5~16.7 秒长音频、走整段喂入，所以能命中；真人喊话走 live 每秒切段，所以 0 命中。两个现象不矛盾，根因同一。

## 3. 修复与落地
- worker live 改为：**循环外一个 `create_stream()`、100ms chunk 滚动喂入同一 stream、`while is_ready` 内 decode/get_result、命中后 `reset(&stream)` 同一 stream**。源码 sha `a8cf4fb4…` → `4c2a160b…`（备份 `src/main.rs.pre-framing-20261213`）。
- 本地编译验证：x64 + aarch64 均成功；aarch64 产物 sha `e1f1d0bf…`（旧 `1953245a…`）。编译踩坑：aarch64 链接需 `CARGO_TARGET_AARCH64_UNKNOWN_LINUX_GNU_LINKER=aarch64-linux-gnu-gcc`（否则 lld 报 `--fix-cortex-a53-843419 only supported on AArch64`）；预编译库经 gh-proxy 下载后用 `SHERPA_ONNX_ARCHIVE_DIR` 指定。
- 板上受控替换（`md_kws_framing_fix_deploy.py`，含前置 sha 校验=防错基线替换）：前置 sha 匹配 → 备份 `md-kws-worker.pre-framing-1953245a` → 上传新 sha 匹配 → 官方 wav 正对照 **10/9 命中 `OFFICIAL_POSITIVE_PASS`**（wav 模式无回归）。证据 `kws-framing-fix-apply-20261213.json`。
- **本地滚动逻辑闭环验证**：给验证副本加 `--stream-file` 模式（100ms 喂单 stream，与板上 live 完全同一解码路径），4 个官方 wav 全部命中多字词（zh_3/zh_5/zh_4/zh_6），`STREAM_LOGIC_OK`。证据 `kws-streamlogic-verify-20261213/result.json`。与第 2 节切帧漏检形成正/负对照。

## 4. 判据与门禁
- 新判据 `md_kws_framing_fix_judge.py`：锚源码 sha/官方一手/切帧对照/滚动验证/板上部署/两轮真人窗口，自检 2/2（含篡改切帧证据必红）、真判 **25/25 `KWS_FRAMING_FIX_OK`**。
- 门禁 `selftest_all.sh` §4.131；台账 88→89 工具，`tool_criteria_current` 2937→2962，一致性 `REGISTRY_GATE_CONSISTENCY_OK tools=89 gate_anchor=89`。

## 5. 诚实边界（关键）
- **修复逻辑正确 ≠ 真人喊话命中**：修复后开 45s 窗口复测（已请用户正常音量喊话），新版 worker 只在命中时打印事件，故 `frames_none=0 / hit_count=0` 无法判断"是否采到声音"，窗口仍无命中。证据 `kws-realvoice-positivecontrol-framing-fix-20261213.json`。
- 真人正对照 **UNVERIFIED**。下一步需麦克风能量诊断（新增只读探针 `md_mic_energy_probe_board.py`，采 3s 静音基线 + 12s 喊话窗口算 RMS/峰值）：先确认麦克风在 live 链路真的收到声压，再判断是发音/词表/阈值问题。
- 误唤醒率、功耗仍 UNVERIFIED。
- 全程 worker 独立进程、纯读音频 + stdout 打印事件；**零 intent、零 torque、零 HOME/0x0B、零上力、零 robotd 改动**；未接线到任何动作。`ship_verdict=NOT_SHIPPABLE` 不变。

## 6. 回滚点
- worker 回滚：`/opt/robot/kws/md-kws-worker.pre-framing-1953245a`（部署脚本 `--stage rollback`）。
- 源码回滚：`.workbuddy/evidence/kws-worker-src/src/main.rs.pre-framing-20261213`。
