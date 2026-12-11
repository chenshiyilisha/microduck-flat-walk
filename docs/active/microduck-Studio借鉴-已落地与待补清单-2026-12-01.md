# Studio 借鉴：已落地与待补清单（2026-12-01）

_用户 2026-12-01 两次要求：先「把 P1–P5 卸力回执和模型包补上」，再「把 P2–P5 四条补上，先出离线判据脚本」。_
_本清单按**最终真实状态**：原 7 条已落地（B1–B7）+ 先后补 6 条（B8–B13）= **已落地 13 条**；_
_原 5 条待补（P1–P5）**全部补为离线判据** ⇒ **待补 0 条**。单一权威=`.workbuddy/scripts/md-console/borrow_contract.json`。_

## 一、已落地 13 条（borrowed）

| # | 借什么 | 一手出处 | 落地位置 | 自检 | 边界 / 未决 |
|---|---|---|---|---|---|
| B1 | 读数新鲜度（超时过期/清空） | fanhao Studio README 10 s + `web/m/app.js` `STALE_MS=1500` | `microduck-live-monitor/md_monitor_judge.py` F 判据 | 11/11 | 帧内 `t` 相对秒非墙钟；陈旧→UNVERIFIED 不填 0 |
| B2 | 上手清单三态 + 指纹 | fanhao Studio README「去做/已完成/跳过」 | `md-console/md_unverified_state.py` | 11/11 | 不翻 ship_verdict；无证据拒 done |
| B3 | 真回包录制/离线回放 | fanhao `dev/record_robotd.py` | `microduck-live-monitor/md_record_robotd.py` | 5/5 | 口令走 `MD_SSH_PASS` 一次即删；指纹锚定 |
| B4 | 11 条边界/验证不变量 | `microai-lab/microduck-studio` + 官网开发者指南 | `deploy_chain_contract.json#borrowed_ids` + `check_deploy_chain.py` | 31/31 | 借契约不借实现；官方 XL330 线 |
| B5 | replay 零状态误差 + 双算法互算 | `ros-claw/microduck` README | `md_record_robotd.py` 离线回放 | — | 其仿真成功率不作验收目标 |
| B6 | 证据分级显式化 | `ros-claw` `docs/servo.md` | 本项目 UNVERIFIED/COLLECTED/「这是推的」体系 | — | 不改状态字段名 |
| B7 | 15 关节中位角 `home_deg` | `JoyandAI/OpenMicroDuck` 部署 JSON | 装机 `identify` 参考姿态表（台账） | — | 不替代装机实测 |
| **B8**（原 P1） | 卸力回执：`relaxed()` 三态 + `on_bus()` 只认回执后查询 + 四态 | fanhao `studio/estop.py` | `microduck-live-monitor/md_estop_judge.py` | **21/21** | `accepted:true`≠已卸力；不证明真机已卸力 |
| **B9**（新增） | 模型包校验：归档边界 + 部署合同 + ONNX sha | fanhao `studio/model_package.py` | `microduck-live-monitor/md_model_pkg_judge.py` | **16/16** | 解包通过≠图兼容；`validate_policy=UNVERIFIED` |
| **B10**（原 P2） | 断连停步提示三态 + 重连按钮 + 不填造 | fanhao `web/m/app.js` | `md-console/md_stale_banner_judge.py` | **22/22** | 不证明真机 deadman 停步 |
| **B11**（原 P3） | 保真度披露：量级+局限+失败项，代理不冒充目标 | `ros-claw` `PHYSICAL_FIDELITY_AUDIT.md` + README（一手逐字核） | `md-console/md_fidelity_disclosure_judge.py` | **15/15** | 判据独立于被测值；sim-only 不证明物理准确 |
| **B12**（原 P4） | 失败实验保留：失败项+原型+冻结引用+五类目 | `ros-claw` README | `md-console/md_failed_experiment_judge.py` | **13/13** | 结构保留≠结论正确 |
| **B13**（原 P5） | 手机视觉 token 结构断言（笔宽/指示条/分组/token） | fanhao `web/m/mobile.css` | `md-console/md_mobile_visual_judge.py` | **9/9** + 基线 STRUCTURE_OK | 只断一手源未改坏；不照抄 iOS 卡片风 |

**合计自检**：B1 11 + B2 11 + B3 5 + B4 31 + B8 21 + B9 16 + B10 22 + B11 15 + B12 13 + B13 9 = **154 项判据全绿**（B5/B6/B7 为方法论/数据，无独立 selftest）。

## 二、待补 0 条（pending 已清零）

| 原 # | 缺口 | 状态 | 去向 |
|---|---|---|---|
| ~~P1~~ | 卸力状态机 | ✅ 已补 → B8 | 离线判据；真机回执联调待板在线 |
| ~~P2~~ | 断连停步提示 | ✅ 已补 → B10 | 离线 banner 判据；真机 deadman 待板在线 |
| ~~P3~~ | 保真度披露 | ✅ 已补 → B11 | 披露纪律判据；量级/局限由报告填写 |
| ~~P4~~ | 失败实验保留 | ✅ 已补 → B12 | 结构保留判据；异常处置继续保留 |
| ~~P5~~ | 手机视觉 token | ✅ 已补 → B13 | 一手源结构断言；不照抄样式 |

> 模型包校验（原属"验证边界 UNVERIFIED"）另补为 B9。pending 清空不是"删待办假绿"：
> `borrow_contract.json#pending_cleared_reason` 逐条点名 P1–P5 去向，门禁校验"删交代/缺去向必红"（selftest 含 2 条对应负对照）。

## 三、状态口径

- **已落地 ≠ 真机通过**：B8–B13 都是离线判据（判 busStatus 快照 / zip 结构 / banner 输入 / 报告结构 / 清单结构 / CSS 结构），自检绿只证明判据逻辑正确；真机卸力回执、模型 `validate-policy`、deadman 停步全 `UNVERIFIED`。
- **判据独立于被测值**：B11 的 magnitude 数值不参与 PASS 判定；B13 只断一手源结构未改坏，不评价 UI 美观。
- 门禁全绿只证明契约结构自洽 + 逐条有出处/落地，不证明任何真机能力。
- `live_hardware_accessed=false`、`ship_verdict=NOT_SHIPPABLE` 不变；板离线（两 IP 不可达）。

## 三·补、P1–P5 的 live 真机项（2026-12-01 补联调链，不是补通过）

用户要求「把 P1–P5 的 live 真机项也补上」。补的是**可执行的真机联调器** `md_live_verify.py`，不是把离线判据冒充真机通过。

| live 项 | 对应 | 前提 | 写操作 | 真跑结果（2026-12-01） |
|---|---|---|---|---|
| L1 卸力回执 | P1 | board | ✅ `robot.relax` 需 `--apply` | `UNVERIFIED`（板离线）；`robot.busStatus` 只认回执后查询看到 OFF |
| L2 断连停步 | P2 | board | 否 | `UNVERIFIED`（板离线）；真机 monitor 帧驱动 banner，deadman 自身停步须人工断网 |
| L3 validate-policy | P3 | board+venv | 否 | `UNVERIFIED`；须用户提供板上 `validate-policy` 报告且 `live_validated=true`，披露合规≠图兼容 |
| L4 失败实验保留 | P4 | repo | 否 | ✅ **PASS（仓库实扫，非板在线）**：五类目+失败项 reason/evidence 齐全；空仓库负对照必 FAIL |
| L5 手机视觉 | P5 | adb | 否 | `UNVERIFIED`（adb 无设备）；一手 CSS 结构未改坏，移动端实机截图须人工核 |

**真跑前提门禁**：`check` → `PRECONDITION_FAIL`；board=false（两 IP ICMP/SSH22 全不可达、ARP 无条目）、adb=false、venv=true、repo=true。写操作默认 dry-run，口令只走 `MD_SSH_PASS` 一次即删、不进 argv/文件/日志。`selftest` **14/14**，含「前提改坏不发包」「dry-run 不写」「披露合规但无真机回执仍 UNVERIFIED」「空仓库扫描 FAIL」「口令 pop 一次性」「needs 元负对照」。

🔴 **五条 live 项里四条仍 UNVERIFIED，只有 L4 是本地实扫 PASS**；`live_hardware_accessed=false`、`ship_verdict=NOT_SHIPPABLE` 不变。板在线后按上表命令逐条消项。

## 四、单一权威与核验

- 契约 JSON：`.workbuddy/scripts/md-console/borrow_contract.json`（borrowed 13 / pending 0 / forbidden 6，`layer=code` 恒 0，pending 清空有交代；新增 `live_verification` 段记五条 live 项状态）
- 门禁：`.workbuddy/scripts/md-console/md_borrow_contract.py` `check` PASS / `selftest` 14/14
- live 联调器：`.workbuddy/scripts/microduck-live-monitor/md_live_verify.py` `check` / `run L1..L5` / `selftest` 14/14
- 工具台：borrow 组 17 工具（契约/卸力/模型包/断连/披露/失败实验/视觉 各 judge+selftest + live_check/live_l4_scan/live_selftest），共 45 工具，服务端 selftest PASS
- 完整契约说明：`docs/active/microduck-Studio底座与取长补短契约-2026-12-01.md`
