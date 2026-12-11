# 发声/表情写类 RPC 探测：accepted 是「入队」不是「物理动作」

_2026-12-04 晚，用户授权「接着探写类方法，先试发声和表情」。_
_**范围严格限定**：只调 `robot.sound` / `robot.mouth`，未碰 `robot.move`/`enable`/`net.connect`/任何配置写；未改固件/配置/寄存器。_

## 0. 结论

- `robot.sound`（greet/chirp/coo）与 `robot.mouth`（open=0.5）4 个合法写全部 `IntentResult.accepted=true`。
- 3 个负对照（假 tag / 多字段 `bogus` / open 类型错）全部 `RPC_ERROR code=-32602`（INVALID_PARAMS）。
- 判定 `SOUND_MOUTH_PROBE_PASS`：**写路径真跑、假参数必红**，符合项目"每个写路径真跑负对照"纪律。

**诚实边界（重要）**：`accepted=true` 只代表意图被 robotd 接受入队，**不等于物理动作发生**：
- sound：入队播放循环，听感**待用户确认**（同 12-03 `robotctl quack` 的"听感待确认"）。
- mouth：`robot.mouth` 走 `apply_intent → set_mouth` 驱动嘴部舵机（一手 `main.rs:5404`），而整机舵机未接 ⇒ RPC 接受了但嘴很可能没动。**不能把 RPC accepted 当表情生效**。

## 1. 一手契约（control48 源码树）

- `robot.sound` params = `{"tag": SoundTag, "hold"?: bool}`，`#[serde(deny_unknown_fields)]`；`SoundTag` 7 值 snake_case：`alarm/greet/inquire/peck/chirp/coo/wheee`（`duck-ipc-proto/src/lib.rs:2177-2219`）。
- `robot.mouth` params = `{"open": f64}`（0=闭 1=全开，被 clamp），`deny_unknown_fields`（`:2351`）。
- dispatch（`robotd/src/main.rs`）：
  - sound `:5554-5564`：`has_voice` 才 `request_sound` + accepted，否则 `refused("this robot has no voice...")`。注释明写 sound "moves nothing"、跌倒时也放行（诊断价值），**不碰舵机**。
  - mouth `:5404-5407`：`apply_intent(set_mouth)` + accepted；read-only 模式在 `:5392` 先拒全部 motor commands（含 mouth）。
  - 两者都返回 `IntentResult`（accepted + 可选 reason），不是裸 true/false。

## 2. 板上前置实测（只读）

- `robotd.toml` 的 `[audio]` 段：**键带引号** `["audio"]` / `"bank" = "/opt/robot/feetech-ft5-r5/voice-bank"`。普通正则 `^\[audio\]` 匹配不到——第一版脚本误报"无 [audio] 段"，修正则后才对上（`md_audio_bank_board.py`）。
- voice-bank：7 个 tag 全有 wav（alarm 10 / chirp 12 / coo 10 / greet 12 / inquire 10 / peck 10 / wheee 18，共 82 个），`bank_exists=true`。
- 声卡：`aplay -l` 见 card1 `aic3104`（tlv320aic3x），ard 0 rockchiphdmi。
- `has_voice_expected=true`（audio enabled + bank 非空）。最终以 `robot.sound` 的 `IntentResult` 为准 → 实测 accepted=true，坐实板上真有 voice。

## 3. 写类调用与回包（证据）

证据：`.workbuddy/evidence/rpc-capability-20261204/sound-mouth-probe.json`。

| call | params | 结果 | 期望 | match |
|---|---|---|---|---|
| sound_greet_ok | `{"tag":"greet"}` | OK accepted=true | ACCEPT | ✓ |
| sound_bogus_tag | `{"tag":"definitely_not_a_tag"}` | RPC_ERROR -32602 | REJECT | ✓ |
| sound_extra_field | `{"tag":"chirp","bogus":1}` | RPC_ERROR -32602 | REJECT | ✓ |
| sound_chirp_ok | `{"tag":"chirp"}` | OK accepted=true | ACCEPT | ✓ |
| sound_coo_ok | `{"tag":"coo"}` | OK accepted=true | ACCEPT | ✓ |
| mouth_half_ok | `{"open":0.5}` | OK accepted=true | ACCEPT | ✓ |
| mouth_bad_type | `{"open":"not_a_number"}` | RPC_ERROR -32602 | REJECT | ✓ |

判定器 `md_sound_probe.py`：合法写须 `OK` 且 accepted≠false，负对照须 RPC_ERROR 或 accepted=false；两者都过才 `SOUND_MOUTH_PROBE_PASS`。selftest **6/6**（含"合法调用被拒→WRITE_PATH_REJECTED"、"负对照没拒→NEGATIVE_CONTROL_FAIL"、"accepted=false 不算 PASS"三个负对照）。

## 4. 工具与门禁

- 新增 `.workbuddy/scripts/microduck-rpc-capability/` 下：`md_sound_probe_board.py`（板侧最小写类调用+负对照）、`md_sound_probe.py`（判定+selftest）、`md_audio_{precondition,bank,locate}_board.py`（只读前置）、`md_board_runner.py`（通用上板 runner）。
- 统一门禁新增 4.10（runner 13 判据）、4.11（sound 6 判据），rc=0，工具判据 469→**488**，`ALL_SELFTESTS_PASS`。
- 通用 runner 固化为上板标准入口：`PY md_board_runner.py <板侧脚本.py> [--out PATH] [--no-sudo] [--args '...']`（口令 stdin + 指纹锚 + sftp + sudo -S -p ''），已记入 MEMORY.md，避免重复造轮子。

## 5. 边界与下一步

- **请用户确认听感**：greet/chirp/coo 三次发声是否真从喇叭出来（我只拿到 RPC accepted，无法替你判断声音）。
- **表情待整机**：`robot.mouth` 的 accepted 不代表嘴动了；舵机接上后重校零位、再验证嘴部 physical 响应。
- `wheee`（持续音，hold）、`theremin`（需 ToF 帧 + 开关）、`chorale`（需第二只鸭）本轮未探。
- `ship_verdict=NOT_SHIPPABLE` 不变（舵机未接、五项判据未过、家庭暴露面未加固）。
