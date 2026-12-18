# Kotlin/App BLE 协议与板端 v167 一致性核查 — 2026-12-18

> 一手判据：`.workbuddy/evidence/kotlin-ble-parity-20261218.json`（`KOTLIN_BLE_PARITY_OK`，6 维，9/9 自检含 7 负对照）。
> 省 token 入口：`md_toolbox.py --find "Kotlin有问题吗"`。
> 本轮**纯离线只读源码核对**，不编译、不连板、不跑真机 App；`ship_verdict=NOT_SHIPPABLE` 不变。

## 0. 用户问题与诚实结论

用户 13:18 说"Kotlin 也存在问题"——背景是同日 13:1x 我刚查出 **Python 客户端第 2 帧解密失败根因 = nonce 字节布局写错**（旧 `8×0‖uint32_le`，板端 snow 0.10 是 `4×0‖uint64_le`）。

**核查结论：Kotlin/App 侧没有 Python 那个 nonce bug，源码与板端逐字节自洽。** 但这是**静态源码核对**，不是真机 App 跑通——真机端到端验证仍需 Android 设备 + 板现场，标 `UNVERIFIED`，不冒充已验证。我没有为"找 bug"而硬造 bug。

## 1. 一手源码逐字节核对（C1-C6）

| 维度 | Kotlin/App 源码 | 板端 v167 源码 / 规范 | 判定 |
|---|---|---|---|
| C1 nonce 布局 | `ChaChaCore.initIV(output,n)`：`output[14]=(int)iv`、`output[15]=(int)(iv>>32)`、`output[12/13]=0`；`ChaChaPoly` setup 用 `initIV(input, n++)` | snow 0.10 `resolvers/default.rs:380-381`：`nonce_bytes=[0u8;12]; nonce.to_le_bytes()→nonce_bytes[4..]` = `4×0‖uint64_le` | ✅ 一致（Noise 规范 4+8） |
| C2 split 起点 | `split()` 用 `Noise.createCipher("ChaChaPoly").initializeKey(key, 0)`，counter 从 0 起 | transport cipher nonce 从 0 起 | ✅ |
| C3 首帧顺序 | `handshake()`：`hello` → `system.authenticate`（`RobotSession.kt:223-270`） | `session.rs:265-269` PIN 门**同时放行** `SystemAuthenticate \| Hello`；`link.rs:47` "first write is authenticate" 只是 MTU 学习假设（bluez 每次 inbound write 更新 mtu，只影响回包分块），**非协议门控** | ✅ 合法 |
| C4 分块/MTU | 出站固定 20B floor（`FLOOR_MTU`），**不请求 MTU 协商**（真机翻案：requestMtu 致首条 hello 被 `ERROR_GATT_WRITE_REQUEST_BUSY` 拒）；入站 `for_replies` reassembler | `link.rs:99-100` 20B 是 BLE 链路必须支持的最小 chunk | ✅ |
| C5 明文帧 | `request()`：`removeSuffix("\n").removeSuffix("\r")` + 拒绝含 `\n`/`\r`（`BLE_MULTILINE_REQUEST`） | 板端单行 JSON RPC，`Reassembler` 按整行处理 | ✅ |
| C6 诚实边界 | 静态核对结论，非真机验证 | — | ✅ 不冒充 verified |

## 2. 为什么 Kotlin 没踩 Python 的坑

Python 客户端 `md_noise_nnpsk0.py` 旧实现手写 nonce：`8×0‖uint32_le`，counter 落在第 8-11 字节；板端 snow 把 uint64 counter 放第 4-11 字节。n=0 两边全 0（握手+首帧 authenticate 都过），n≥1 起落位不同 ⇒ `decrypt error`。

Kotlin **不手写 nonce 字节**：它用 southernstorm noise-java 审计过的原语，`initializeKey(key,0)` + 库内部 `initIV` 按 Noise 规范把 64 位 counter 放 word[14/15]（即字节 4-11 小端）。所以天然与板端一致。**这也反证了 Python 修复方向正确**（改成 `b'\x00'*4 + struct.pack('<Q', n)`）。

## 3. 负对照（改坏任一维必红）

`md_kotlin_ble_parity_judge.py --selftest` 9/9：真实链 OK + 7 个内存注入负对照：
`inject_nonce_counter_wrong`（把 initIV 的 iv 写到 word12）、`inject_split_nonce_nonzero`（split 从 nonce=1）、
`inject_chunk_not20`（分块改 64B）、`inject_multiline_allowed`（放行多行）、
`inject_auth_order_claim`（PIN 门只放行 authenticate）、`inject_verified_claim`（伪造真机已验证）、
`inject_src_missing`（源文件缺失）+ 稳定性复判。

## 4. AI 入口（省 token）

```
md_toolbox.py --find "Kotlin有问题吗"       # 定位本判据
md_toolbox.py --describe kotlin-ble-parity --brief
md_kotlin_ble_parity_judge.py --selftest     # 9/9
md_kotlin_ble_parity_judge.py --out <evidence>  # 真判（离线）
```

## 5. 边界 / 未闭环

- **真机 App 端到端 UNVERIFIED**：本判据只证源码静态一致性，不编译 Kotlin、不在 Android 设备跑。要真机验证需：Android 设备 + PIN + 板现场，走 `system.authenticate → net.status` 全流程。
- Kotlin `handshake()` 先 hello 是协议合法的，但首启板 hello 可能被 updaterd 关闭回 `INTERNAL_ERROR("Updater is not answering")`——Kotlin 已用 `isHelloDegradable()` 降级处理（`RobotSession.kt:120-122`），这是设计结果非 bug。
- 若将来真机 App 复现第 2 帧失败，优先查 App 用的 noise 库版本/实现是否与 southernstorm 一致，而非照搬 Python 的 nonce 修法（Kotlin 本就没那个 bug）。
- 全程零连板零真机零写板零 intent 零 torque。`ship_verdict=NOT_SHIPPABLE` 不变。
