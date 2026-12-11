# 门禁可信度审计：CLI 层「改坏必红」（2026-12-04 22:00）

_用户「继续研究完善 / 请继续完成未完成的任务」。22 项 backlog 任务已全 completed，软件侧唯一挂着的「扫码触发源」经一手确认不在可落地范围（见 §4）。本轮转向审计门禁自身的可信度——判据从 454 堆到 568 全靠判定器把关，若某个判定器 CLI 路径是恒真 PASS，前面所有证据判定都是假绿。_

## 0. 为什么做这个

- 每套证据判定器都带 `--selftest` 负对照，但它们只测**内部纯函数**（`judge(facts)`）。
- 统一门禁对每套判定器的 `--run` CLI 路径**只跑正对照**（真证据 → PASS）。
- 项目铁律第 3 条：`只测内部不测 CLI=假绿`。若 CLI「读文件 → 判定 → 输出 verdict」这段写错（如恒打印 PASS、读错字段、解析错 JSON），selftest 发现不了，门禁却照样全绿。

## 1. 做法

新工具 `md_gate_cli_audit.py`（纯离线，不碰板子、不改真证据）：

1. 对每套判定器：用真证据走 CLI，断言基线 verdict == PASS（基线不绿则审计无效，直接判 FAIL）。
2. 深拷贝真证据、篡改**一个**关键字段，写临时 JSON，再走 CLI，断言 verdict != PASS（必须变红）。
3. 任一篡改后仍 PASS ⇒ `FALSE GREEN`，审计 FAIL。
4. 工具自身 `--selftest`（4/4）：用内存里的「恒真判定器」负对照证明——若判定器恒吐 PASS，本审计器会判 `AUDIT_FAIL`，不是摆设。另测基线不绿拒绝、CLI 解析失败处理。

## 2. 结果：8/8 判定器，21/21 篡改全红（`CLI_AUDIT_ALL_RED`）

证据 `evidence/rpc-capability-20261204/cli-audit.json`。

| 判定器 | 基线 PASS | 篡改用例 → 实际红 verdict |
|---|---|---|
| `md_pin_judge` | PIN_CHANGE_VERIFIED | 明文 PIN→LEAK；nobody 写成功→INVALID；回读不匹配→NOT_VERIFIED；基线非出厂态→ABORTED |
| `md_qr_daemon_judge --run-deploy` | QR_DAEMON_DEPLOY_VERIFIED | socket 666→NOT_VERIFIED；无 robot 组→NOT_VERIFIED；部分拷贝→NOT_VERIFIED |
| `md_qr_daemon_judge --run-verify` | QR_DAEMON_VERIFY_VERIFIED | nobody 能触发→INVALID；门控绕过→NOT_VERIFIED；traceback→NOT_VERIFIED |
| `md_btd_runtime_judge` | BTD_RUNTIME_FULL_PASS | proc_groups 非 list→INVALID；主进程查询失败→INVALID；进程组 stale→CHAIN_PASS_PROCESS_STALE |
| `md_wifiqr_board_judge` | WIFI_QR_BOARD_PASS | 负对照通过→INVALID；取帧失败→UNVERIFIED |
| `md_persist_judge` | PERSIST_CHAIN_PASS | 负对照通过→INVALID；帧字节错→UNVERIFIED；非固定路径→UNVERIFIED |
| `md_sound_probe` | SOUND_MOUTH_PROBE_PASS | 负对照 call 破→NEGATIVE_CONTROL_FAIL；合法 call 破→WRITE_PATH_REJECTED |
| `md_deepdive_judge --detector` | DETECTOR_DAEMON_INACTIVE | 假方法非 unknown-method→INVALID |

**结论**：现有 8 套证据判定器的 CLI 判定层不是恒真摆设——每套改坏关键字段都会拒绝。这补齐了此前只测内部纯函数的盲区。

## 3. 踩坑（审计器自身的 bug，已修）

1. `md_qr_daemon_judge.py` 在 `microduck-wifi-qr` 目录而非 `rpc-capability`，初版路径写错 → 基线 PARSE_ERROR。修：`_script()` 跨两目录解析。
2. wifiqr/persist/sound 判定器输出 **indent 多行 JSON**，初版只取最后一行 → PARSE_ERROR。修：对整段 stdout 用 `JSONDecoder.raw_decode` 抓首个 JSON 对象（单行/多行兼容）。
3. 字段名含 `.py`（`copied.md_wifi_qr_trigger.py`）被点路径切碎 → KeyError。修：专用 mutator 直接改 key。
4. mutator 函数对象在 CASES 模块求值时未定义 → NameError。修：包成 lambda 延迟绑定。

以上 4 个都是**审计器自身**的 bug，不是被审判定器的问题；修完全部 21 用例变红。这本身也印证了「代码写出来必须真跑」——不真跑，这些 bug 会让审计器永远停在 PARSE_ERROR 而无人发现。

## 4. 软件侧唯一挂项的诚实结论：扫码触发源不在可落地范围

- 板上 `md-wifi-qr.service` 已常驻，`/run/wifi-qr/scan.sock`（0600 owner btd）只收 `{"cmd":"scan"}`，门控实测已连时 `rejected/not_armed`，nobody 负对照拒。
- **BLE 触发需改固件白名单**：一手 `btd/src/route.rs` 的 BLE 暴露子集是 provisioning/status/update，`net.scan/net.connect` 在列，但**没有触发板载摄像头扫码的方法**；要加就得改路由表 + 重编译烧录固件，属高风险不可回滚。
- **App 侧是独立路径**：`PairScanActivity` 用手机摄像头 ML Kit 扫码，与板载摄像头取帧解码（`md_wifi_qr` + zxingcpp）是两条不相干链路，App 现有方法不需要也不会触发板载扫码。
- 结论：守护提供的受权限保护显式入口已就绪；触发源（App/BLE/按钮）要接属固件/产品设计变更，不是「没做完的软件任务」。端到端解码仍需断网进 BLOCKED + 摆真二维码 + 显式触发。

## 5. 门禁与产物

- 统一门禁新增 §4.18（4 自检 + 8 基线 + 21 篡改 = 33 判据），工具判据 **568 → 601**；全量 `ALL_SELFTESTS_PASS` rc=0。
- 新工具：`md_gate_cli_audit.py`（自检 4/4，真跑 8/8 + 21/21）。
- 证据：`cli-audit.json`（`CLI_AUDIT_ALL_RED`）。
- 本轮**未改板子**：纯离线审计，未写寄存器/配置/socket，未改任何真证据。

## 6. 不变边界

`ship_verdict=NOT_SHIPPABLE` 不变：整机舵机未接、HOME/五项/重校零位 BLOCKED；ToF 摆靶、摆码解码、sound 听感、mouth 物理动作均非软件侧能闭环。本轮只加固了「验证体系本身的可信度」，不改变整机交付结论。
