# 音频 capture 独占争用根因：KWS live 常听 Device busy 的一手定位

日期：2026-12-13　专家视角：栈工（音频链路/唤醒链）　性质：**历史根因诊断 + 判据固化**（修复见 `microduck-音频capture共享修复-ALSA-plug-dsnoop-2026-12-13.md`）

## 0. 一句话结论

上一轮 KWS worker 的解码 bug（tail padding）已修、官方真人 wav 板上命中 10 词，但 **live 常听仍 `Device busy`**。本轮一手查清：这不是 KWS worker 的问题，而是**一级门控（pet-detect）用 `plughw:aic3104,0` 独占板上唯一的 capture subdevice，二级 KWS 用 `dsnoop` 想读同一个 hw slave 被挡**——两级唤醒链的两个消费者在抢同一只麦克风。诊断已固化为判据 `md_audio_capture_contention_judge.py`（自检 8 负对照、真判 29/29）。**解开方案涉及固件/功能取舍，标待拍板，本轮不改板、不刷机。** 后续同日已完成修复闭环（显式 `capture_device` + ALSA `plug→dsnoop`，pet 与 KWS 共存，KWS live 读到帧且无 `Device busy`），见修复文档；本文保留为当时诊断证据链。

## 1. 现象与进展背景

- KWS worker 上板后，wav 模式正对照已闭环（修 tail padding 后 9 wav 命中 10 个官方期望词，见 `microduck-KWS真人正对照根因修复-查一手官方文档-2026-12-13.md`）。
- 但 live 模式实测 `Device or resource busy`，现场真人喊话正对照、误唤醒率、功耗全部 UNVERIFIED。
- 待机两级唤醒链（ECO/BALANCED/ALERT）设计的正是"一级 SoundSentry RMS 门控 → 二级 KWS"，两者都要读 mic——本轮定位为何二者无法共存。

## 2. 一手证据链（全部 2026-12-13 实采，零板写）

### 2.1 板上进程树与设备占用（`audio-owner-tree-20261213.json` / `audio-share-probe-20261213.json`）

| 事实 | 一手观测 | 含义 |
|---|---|---|
| arecord 归属 | PID 66140，父 66104 = `/opt/robot/fanhao/robotd`，cgroup=`system.slice/robotd.service`，父链止于 PID 1 | **是 robotd 的子进程，不是遗留/外部占用** |
| 采集命令 | `arecord -D plughw:aic3104,0 -f S16_LE -r 16000 -c 1 -t raw` | 与 pet-detect worker 源码参数逐字一致 |
| fuser | `root 66140 F...m /dev/snd/pcmC1D0c: arecord` | 独占 capture PCM |
| 硬件能力 | `card 1: aic3104 ... Subdevices: 0/1` | **只有一个 capture subdevice** |
| dsnoop 实测 | `arecord -D dsnoop:CARD=aic3104,DEV=0 ...` → `snd_pcm_dsnoop_open unable to open slave` / `Device or resource busy`，RC=1 | dsnoop 打不开被独占的 slave |

### 2.2 配置来源（`audio-config-source-20261213.json`）

- robotd **实际读**的 `/etc/robot/feetech-ft5/robotd.toml:42` 显式 `"pet_detect" = true`。
- `/etc/robot/robotd.toml`（mediad/robotctl configure 视角）里 `# pet_detect = true` 仍是注释默认。
- 源码 `pet_detect_resolved()` 默认 `self.pet_detect.unwrap_or(false)` —— 即默认关。**板上被显式打开**，所以 arecord 才在跑。这是早前有意配置（抚摸检测/环境音哨兵），不是本轮引入。

### 2.3 源码锚（同源树 sha 一手实算）

| 文件 | sha256 | 关键片段 |
|---|---|---|
| `robotd-params/src/lib.rs` | `f24d9878…` | `capture_device()`：`if device.contains(',')` 否则 `format!("{},0", self.device)` → `plughw:aic3104,0`；`pet_detect` 默认 `false` |
| `robotd/src/main.rs` | `8bf5662d…` | pet worker spawn 条件 `audio.enabled && pet_detect_resolved(mode) && model.exists()`；`alsa_device: params.audio.capture_device()` |
| `pet-detect/src/worker.rs` | `e4c50deb…` | `spawn_arecord` 用 `Command::new("arecord")`、`-D device -f S16_LE -r 16000 -c 1 -t raw`；`PetConfig` 默认 `alsa_device=plughw:aic3104,0` |

### 2.4 ALSA 官方语义（一手原文落盘）

`https://www.alsa-project.org/alsa-doc/alsa-lib/pcm_plugins.html`（sha `74a08ff1…`，查证 2026-12-13）逐字：
- dsnoop "splits one capture stream to more. It works the reverse way of dmix plugin, reading the shared capture buffer from many clients concurrently."
- 关键约束：`hw`/`plughw` 直连是 raw 无转换、独占 kernel PCM；dsnoop 的 `slave` 要打开同一个 hw。**plughw 直连与 dsnoop 无法同时拿到唯一 subdevice**；要共享，所有客户端都得走 dsnoop。

## 3. 根因判定

```
[aic3104 capture：唯一 subdevice 0/1]
   ├─ pet-detect worker (一级门控) ── plughw:aic3104,0 ── 独占 ✓
   └─ KWS worker (二级唤醒)       ── dsnoop:CARD=aic3104,DEV=0 ── 打不开 slave ✗ Device busy
```

`capture_share_verdict()` 复刻 ALSA 规则，现网 `[(pet,plughw),(kws,dsnoop)]` → `CONTENTION_DIRECT_PLUGHW_EXCLUSIVE`。**这不是 KWS worker 的 bug**（int8/tail-padding 问题已另轮修复并实证），而是 capture 设备独占与共享模式混用。

## 4. 当时的解争用方案（后续已选①并落地）

两条路当时都有代价，未替用户拍板；后续按用户“刷机不用问/都做”授权选①实现：

1. **把 pet worker 的 capture 也改成 dsnoop**（推荐方向且后续已落地；实现采用显式 `capture_device` + 命名 `plug→dsnoop` PCM，而非直接改 playback `device`）：
   - 让一级门控和二级 KWS 都走 `dsnoop:CARD=aic3104`，共享同一 buffer。
   - 卡点：`capture_device()` 从 `[audio] device`（当前 `plughw:aic3104`）派生，而该 `device` 同时给 playback（`sound::Sound::new`）用；**不能简单改 `device`**，否则播放设备也被改成 dsnoop（capture-only）而坏掉。需要在 robotd 增加独立的 capture 设备配置项或显式 dsnoop 派生逻辑 → 改共享源码 + 重编译 + 刷机 + 动 sha 锚点 + 真机验证一级门控与二级唤醒共存。属独立拍板。
2. **关掉 `pet_detect`**（改配置一行）：释放 capture 让 KWS 独用，但**失去一级 SoundSentry 门控**，与"安静时零推理、省电"的两级唤醒目标冲突；且关一级后 KWS 常开推理的功耗/误唤醒仍未验证。

无论哪条，最终都要现场真人喊话验证正对照、误唤醒率、功耗——这三项本轮仍 UNVERIFIED。

## 5. 固化物

- 判据：`.workbuddy/scripts/microduck-stable-motion/md_audio_capture_contention_judge.py`（自检 8 负对照、真判 29/29、`AUDIO_CONTENTION_ROOTCAUSE_OK`）。
- 板级只读探针：`md_audio_owner_tree_board.py`、`md_audio_share_probe_board.py`、`md_cfg_grep_board.py`（均在 `microduck-rpc-capability/`）。
- 证据：`audio-owner-tree-20261213.json`、`audio-share-probe-20261213.json`、`audio-config-source-20261213.json`、`audio-capture-contention-20261213/verdict.json`、`alsa-pcm-plugins.html`。
- 门禁：台账 86→87，§4.61 硬编码 86→87，§4.129 用例（+29 判据）。
- 与已有 `aec-selfwake`（播放↔拾音回声）互补：本判据是"两个 capture 消费者争用同一 subdevice"，独立根因。

## 6. 边界（没有翻绿的部分）

- 本轮**零刷机、零写板配置、零 intent、零上力、零寄存器、零 HOME/0x0B**；所有板级探针只读。
- 诊断 PASS ≠ 当时已修复：本文成稿时 live 常听仍不可用；后续修复轮已单独闭环，见 `microduck-音频capture共享修复-ALSA-plug-dsnoop-2026-12-13.md`。
- 真人喊话正对照、误唤醒率、功耗、两级唤醒共存后的行为——全 UNVERIFIED。
- `ship_verdict = NOT_SHIPPABLE` 不变。
