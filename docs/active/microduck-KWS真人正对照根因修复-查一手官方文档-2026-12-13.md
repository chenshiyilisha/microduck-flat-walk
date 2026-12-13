# MicroDuck KWS 真人正对照根因修复（查一手官方文档，2026-12-13）

## 0. 触发与结论

用户两度强调「有问题查资料」。本轮据此把一个长期挂账问题从推演变成一手实证闭环：

- **问题**：KWS worker 昨天已上板（`/opt/robot/kws`，sha `e425cae2…`），静音零误唤醒、wav/live 解码链"可用"，但真人正对照一直 `UNVERIFIED`；合成 TTS 的"小鸭小鸭/小智同学" wav 全部 `KWS_NONE`。
- **结论（一手实证）**：根因**不是**模型、不是关键词格式、不是 int8 量化，而是**我方 worker 的解码调用顺序 bug**——缺 0.5s 静音 tail padding、`get_result` 在 decode 循环外只调一次。按 sherpa 官方 Rust example 修正后，板上 9 个官方真人 wav 命中 **10 个官方期望关键词**（与官方文档输出逐条一致），静音仍零误报。

## 1. 一手资料（查证 2026-12-13，均落盘证据）

| 来源 | URL / 位置 | 关键事实 | 落盘 |
|---|---|---|---|
| sherpa KWS 官方文档 | `https://k2-fsa.github.io/sherpa/onnx/kws/index.html` | ppinyin 示例 `小爱同学→x iǎo ài tóng x ué`；`:boost`/`#threshold` 参数；KWS=短语级解码非能量检测 | WebFetch 摘录 |
| 该模型官方页 | `https://k2-fsa.github.io/sherpa/onnx/kws/pretrained_models/index.html` | zh-en-3M-2025-12-20；默认 `keywords_score=1`/`keywords_threshold=0.25`；**只用 fp32 展示命中**；int8 仅说明"可用"无验证输出 | WebFetch 摘录 |
| **官方 Rust example** | `raw.githubusercontent.com/k2-fsa/sherpa-onnx/master/rust-api-examples/examples/keyword_spotter.rs` | `tail_padding = vec![0.0; sample_rate/2]` 追加后再 `input_finished()`；`get_result` 在 `while is_ready` 循环内每步调用、命中后 `kws.reset(&stream)` | `.workbuddy/evidence/kws-positive-control-20261213/keyword_spotter_official.rs`，sha `8b5645a2…` |
| 官方模型包 | `github.com/k2-fsa/sherpa-onnx/releases/.../sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20.tar.bz2` | 含真人测试 wav（zh_0-6/en_0-1）+ 官方 keywords.txt；sha256 `68447f4f…` 校验一致 | `.workbuddy/evidence/kws-positive-control-20261213/model.tar.bz2` |

**下载通道订正**：记忆里记「GitHub release 直链 502」，本轮实测是**直连超时**（curl exit 28 / raw 连接重置），而 `gh-proxy.com` 镜像可用（`--noproxy '*' -4`，支持大文件）。已用镜像成功拉取 32.8MB 模型包并 sha 校验一致。这条通道订正已写进台账 note。

## 2. 排除的推演假设（都是"瞎猜"，查资料后逐条否掉）

1. **关键词格式错**？否。官方 ppinyin 示例与我方 `x iǎo y ā x iǎo y ā @小鸭小鸭` 逐音素格式同款。
2. **token OOV**？否。板上实际用的逐音素格式 `t óng x ué`，用板上 tokens.txt（263 token）检查两词 OOV=[]。一度查到旧版本 `tóng xué` OOV，但那不是板上部署的格式——及时订正，没据旧版本下结论。
3. **int8 量化掉召回**？否。把 fp32 encoder/joiner（12M/338K）重命名成 worker 期望名传板 A/B，同样零命中。
4. **合成 TTS 声学问题**？否。用官方**真人** test_wavs 跑旧 worker 也全零命中，排除 TTS 单一因素。

## 3. 根因与修复（本地 x64 先验证，再受控上板）

官方 example 与我方 worker 的差异：

```rust
// 官方（正确）
stream.accept_waveform(wave.sample_rate(), wave.samples());
let tail_padding = vec![0.0f32; (wave.sample_rate() / 2) as usize];   // ← 0.5s 静音
stream.accept_waveform(wave.sample_rate(), &tail_padding);
stream.input_finished();
while kws.is_ready(&stream) {
    kws.decode(&stream);
    if let Some(result) = kws.get_result(&stream) { /* 命中 */ kws.reset(&stream); }  // ← 循环内
}
// 我方旧版（bug）
stream.accept_waveform(SAMPLE_RATE, samples);
stream.input_finished();                       // 无 tail padding
while spotter.is_ready(&stream) { spotter.decode(&stream); }
match spotter.get_result(&stream) { ... }      // 循环外只调一次
```

修复链：
1. 备份 `src/main.rs.pre-tailpad-20261213`（旧 worker 源码，sha `5eeba4e9…`）。
2. WSL 重编译：x64 本地版 sha `dadf7734…`、aarch64 板上版 sha `1953245a…`（`SHERPA_ONNX_LIB_DIR` 指向缓存静态库，`cargo build --release --target aarch64-unknown-linux-gnu`）。
3. 本地 x64 用官方真人 wav 复现官方命中（zh_3→文森特卡索/法国、zh_4→蒋友伯/女儿、zh_5→周望军/落实、en_0→LIGHT_UP）——先证明修法对，再动板。
4. 受控替换板上 worker：备份旧 `e425cae2…` 到 `/opt/robot/kws/md-kws-worker.pre-tailpad-e425cae2`（sha 校验一致），上传新版，板上跑官方 wav。

## 4. 板上实证结果

- 正对照：9 个官方 wav 全部 rc=0，**命中 10 个官方期望词**（zh_3 命中 2 个）：
  文森特卡索、法国、蒋友伯、女儿、周望军、落实、朱丽楠、见面会、LIGHT_UP、LOVELY_CHILD——与官方文档输出逐条一致；zh_0/1/2 无对应关键词、零命中符合预期。
- 负对照：修复后静音 wav 仍 `KWS_NONE`（未引入误报）。
- 安全：只换 `md-kws-worker` 单文件；不刷固件、不设自启、不碰 robotd/torque/intent、不改配置；可回滚。
- 证据：`.workbuddy/evidence/kws-official-positive-{,fp32-}20261213.json`（修前 int8/fp32 均 NO_HIT）、`kws-worker-fix-apply-20261213.json`（修后 PASS + 备份/回滚字段）、`kws-verify-after-fix-20261213.json`（静音零误报）。
- 离线判据 `md_kws_positive_fix_judge.py`：自检 9/9（8 负对照）、真判 26/26 `KWS_POSITIVE_FIX_OK`。

## 5. 顺带发现：live 常听链的音频争用（未解，不碰）

修复后跑 live 模式实测 `Device or resource busy`。板上一手诊断（`audio-busy-who-20261213.json`）：root 常驻进程 `arecord -D plughw:aic3104,0 -f S16_LE -r 16000 -c 1 -t raw`（PID 66140，19:16 起）以 plughw 独占 aic3104 capture。这解释了先前 dsnoop 探针为何时好时坏。**不动该进程**（可能是别的常驻采集），如实记为待机常听链前置约束。

## 6. 边界与状态

- **已证明**：官方真人录音在我方板上（修后 worker + int8 模型）能命中；根因是解码调用 bug；修复可回滚、静音零误报。
- **仍 UNVERIFIED**：用户现场喊「小鸭小鸭/小智同学」命中；误唤醒率；功耗；live 常听（音频争用未解）；深待机 SoC 停摆无法跑 KWS。
- **物理门**：全程零 intent、零上力、零寄存器写、零 HOME/0x0B；`ship_verdict = NOT_SHIPPABLE` 不变。
- **待机状态机刷机线**：因上两条前置未闭环（现场正对照 + 音频争用），本轮不刷常听链，避免造出永不语音唤醒的假功能，标 `BLOCKED` 留证。
