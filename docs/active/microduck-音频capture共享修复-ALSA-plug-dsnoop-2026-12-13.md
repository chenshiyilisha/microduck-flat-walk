# MicroDuck 音频 capture 共享修复：plug→dsnoop 解 KWS live `Device busy`（2026-12-13）

## 1. 结论

上一轮诊断已把 KWS live `Device busy` 根因锁定为：pet-detect 一级门控用 `plughw:aic3104,0` 独占 aic3104 唯一 capture subdevice，KWS 二级常听用 `dsnoop:CARD=aic3104,DEV=0` 抢同一 hw slave。本轮在不关闭 pet_detect、不牺牲一级门控的前提下完成修复闭环：

- robotd 新增 `[audio] capture_device` 显式配置项（默认 `None` 保留 legacy 拼 `,0` 行为）。
- 板上 `/etc/asound.conf` 新增命名 PCM `md_mic_shared`：`type plug` → `slave.pcm "dsnoop:CARD=aic3104,DEV=0"`。
- pet worker 经 `md_mic_shared` 读 S16/1ch；KWS worker 仍走原生 dsnoop S32/2ch；两者共享同一 dsnoop slave。
- 板上复验：pet `arecord -D md_mic_shared` 在跑，第二客户端 `RC=0`，KWS live 读到 36 帧 `KWS_NONE`，无 `Device busy`，robot health 50.66Hz/bus ok/imu ready。

**边界**：真人喊话命中、误唤醒率、功耗仍 UNVERIFIED；零 intent / 零 torque / 零 HOME / 零 0x0B / 零上力；`ship_verdict=NOT_SHIPPABLE` 不变。

## 2. 一手依据（查证 2026-12-13）

| 来源 | 关键事实 |
|---|---|
| ALSA 官方 `pcm_plugins.html`（落盘 sha `74a08ff1…`） | `dsnoop` “splits one capture stream to more … reading the shared capture buffer from many clients concurrently”；`ipc_key_add_uid` 是 per-user 隔离选项 |
| 板上 `/usr/share/alsa/pcm/dsnoop.conf`（证据 sha `115fddb4…`） | 使用固定 `defaults.pcm.ipc_key` / `ipc_gid` / `ipc_perm`，无 `ipc_key_add_uid true` ⇒ root 与 radxa 可共享同一 dsnoop |
| 板上 `/usr/share/alsa/alsa.conf` defaults（证据 sha `34d961ec…`） | `ipc_key 5678293`、`ipc_gid audio`、`ipc_perm 0660`；radxa 在 audio 组 |
| 板上捕获矩阵 `_kws_capture_matrix_20261212.json` | dsnoop 只接受 `S32_LE/2ch`；pet 原用 plughw `S16_LE/1ch` 无法直接改 dsnoop |
| 板上共存实测 `audio-plug-shared-probe-20261213.json` | 原生 dsnoop S32/2ch 双客户端 rc=0；直接 `plug:dsnoop:CARD=...` 语法报 `Unknown parameter dsnoop:CARD`；命名 PCM `plug→dsnoop` 后双客户端 rc=0 且均有字节 |
| 同源固件源码 | `robotd-params/src/lib.rs` 旧 `capture_device()` 拼 `,0`；`main.rs` 把结果传给 `PetConfig.alsa_device`；`pet-detect/worker.rs` 用 `arecord -D device -f S16_LE -r16000 -c1` |

## 3. 修复实现

### 3.1 源码

- `robotd-params/src/lib.rs`：新增 `pub capture_device: Option<String>`，`Default=None`；`capture_device()` 优先返回显式值，否则保留 legacy 推导（旧判据锚 `format!("{},0", self.device)` 与 `if self.device.contains(',')` 原样保留）。
- `robotd-params/src/registry.rs`：登记 `audio.capture_device`；同时补齐历史 proximity 5 键（`proximity.enabled/avoid_m/follow_m/min_zones/sound_on_avoid`），修正此前 `registry` 与 `Params` 键集不一致。
- `robotd-params/src/edit.rs`：编辑器 section 列表补 `"proximity"`。
- 结果：`cargo test -p robotd-params --lib` **111 passed / 0 failed**。
- `cargo board --bin robotd`（zig 0.17.1 真实路径 `/root/.local/opt/zig-0.17.1`）成功；产物 sha `db940b6a2cc2e23401a58e5317af5a17653378dc3e42991c45f7eaecfa2ec69e`，aarch64 ELF，F02/低电/wake-greet/proximity 四组标记全在。

### 3.2 板级配置

- `/etc/asound.conf`（原不存在，创建）：
  ```alsa
  pcm.md_mic_shared {
      type plug
      slave.pcm "dsnoop:CARD=aic3104,DEV=0"
  }
  ```
  ALSA 主配置 `/usr/share/alsa/alsa.conf:14` 本来就包含 `/etc/asound.conf`，因此不再 include 主配置，避免递归。
- `/etc/robot/feetech-ft5/robotd.toml` 的 `["audio"]` 段新增 `"capture_device" = "md_mic_shared"`。该 config 是 robotd 经 systemd drop-in `--params` 实读的那一份（`/etc/robot/robotd.toml` 仍是注释默认，未动）。

## 4. 刷机与验证链

- 回滚点：`/home/radxa/microduck-audio-share-backup-20261213/`（旧 robotd sha `17c83802…`，配置 tar 归档校验通过；`/etc/asound.conf` 原为 ABSENT）。
- 预检 `PRECHECK_OK`：备份自洽、二进制 sha 一致、aarch64、四组功能标记齐。
- 首次 flash 因板侧脚本 `stat -c '%a %U %G'` 的 Python `%` 格式化 `TypeError` 在写板前中止；复验板状态仍为旧 sha、无 asound.conf、无 config 行。修正后幂等重跑。
- 重跑 `FLASH_OK`：`installed_sha256=db940b6a…`，`arecord -D md_mic_shared -f S16_LE -r16000 -c1`，journal 两条 `petting detection listening`，第二客户端 `RC=0`，health `healthy=true`、50.66Hz、bus 0、imu ready。
- KWS live 复验：`KWS_LIVE_START device=dsnoop:CARD=aic3104,DEV=0 frame=1s fmt=S32_LE ch=2`，36 帧 `KWS_NONE`，无 `Device busy`；wav 静音仍 `KWS_NONE`。

## 5. 固化

- 新判据 `md_audio_capture_share_fix_judge.py`：源码/证据 sha 锚 + 逐字片段 + ALSA 事实 + 共存规则纯函数 + 刷机/KWS live 复验；自检 8 负对照 PASS，真判 **46/46 `AUDIO_CAPTURE_SHARE_FIX_OK`**。
- 旧根因判据 `md_audio_capture_contention_judge.py` 同步新 params sha，并改为“历史诊断”口径；自检 8 负对照 PASS，真判 29/29 不变。
- 门禁 §4.130 新增该工具；台账 87→88 工具、`tool_criteria_current` 按全量门禁汇总订正为 2937（原 2840，本轮 +46，并补齐历史口径差）；一致性 `REGISTRY_GATE_CONSISTENCY_OK tools=88 gate_anchor=88 criteria=2937`。
- 源码快照与全部证据在 `.workbuddy/evidence/audio-share-firmware-20261213/`（含 `source-snapshot/manifest.json`）。

## 6. 尚未闭环

- 真人现场喊“小鸭小鸭/小智同学”能否命中：UNVERIFIED（本次只证明音频通道可共存且有帧）。
- 误唤醒率、功耗、与 wake-greet 动作联动：UNVERIFIED / 未接线（联动是独立决定）。
- 物理三项（低压听感、走路非 limp 录帧、HOME/0x0B 零位重校）仍留现场，本轮未碰。
