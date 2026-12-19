# 现场放行总操作卡：起身 / 自主决策 / PS5 遥控共用窗口（2026-12-19）

## 0. 为什么合并

三件事的**代码与判据全部就绪**，卡的是同一批物理门（板在线、扶机、上力、零位、手柄配对、
感知通道）。分开跑三次现场是浪费——合并成一份总卡，一次窗口按依赖顺序做完。
全程 `ship_verdict=NOT_SHIPPABLE`；本卡是准备文档，AI 不刷板、不 enable、不配对手柄、不下发 intent。

## 1. 共用前置（任一不满足 → 对应分支不测）

| 项 | 期望 | 关联 |
|---|---|---|
| 电量 | ≥7.2V，越满越好（上次 7.34V/46% 偏低，建议先充） | 全部 |
| 板在线 + SSH | healthy=true、50Hz、errors0 | 全部 |
| 头颈零位 | 0x0B 已重校（id30/31 raw≈2048，mje 116°→3.5°） | 起身/决策 |
| 力矩/姿态 | 重测瞬间 torque on、手扶机防摔 | 起身/决策 |
| 手柄 | PS5 DualSense 配对（`robotctl pad pair`）+ padd.service active | PS5/决策抢占 |
| 感知通道 | tofd/mapd socket 存在且 fresh | 决策/避障 |

## 2. 执行顺序（硬依赖，跳步=抢跑）

1. **起身重测**（`microduck-起身现场重测准备包-2026-12-19.md`）
   - 扶机侧躺/仰躺 → `robot.do{skill:'stand_test'}` → 观测 gz 是否到 −1
   - 判据：SR（分母=设定次数）、TTS（只算成功样本）、TTF（防假成功）、连续 upright≥1s
   - 重校后若仍卡 −0.55：记录"未改善"，此时才有依据讨论起身专门训练（现在不训）
2. **手柄配对 + padd 恢复**（`microduck-PS5遥控放行准备包-2026-12-19.md`）
   - Create+PS → `sudo robotctl pad pair` → `pad status` 双行验 + `bluetoothctl list` 现 Sony 设备
   - 确认 padd.service active（12-05 FAILED 根因是总线超时，非手柄）
   - 网关自检 18/18 已过；物理门未开时输出 PLAN_ONLY，不执行
3. **决策大脑放行**（`microduck-决策大脑放行准备包-2026-12-19.md`）
   - 代码已就绪（brain.rs 2778 行 + C 产物已持久化板 + B 补丁已刷板），**无需移植**
   - `systemctl enable --now autod`（board 模式默认 idle）→ 恢复 tofd/mapd → 下发 `robot.autonomous {active:true}`（触发站立，扶机）
   - 验证换树：cancel + 新 goal；电量/失联分级降级
4. **避障**（若时间允许）：真机实测 tr/a 算制动区；恢复 duck-detector + 本地 IPC 才能接视觉

## 3. 统一止损（任一触发立即执行）

- 摔机/异常抖动/继续下坠：停 skill → `robot.autonomous {active:false}` → `systemctl stop autod`
  → 回 limp/held 态 → 扶正记录。
- `relax` 是功能停止**非急停**，双足断力有风险；独立硬件 E-Stop 需另拍板。
- `local-force` 绕过板开关，物理门未满足前禁用。

## 4. 现场后收口

- 自采 SR/TTS/TTF 数字（起身）、pad status（PS5）、autod 状态与换树结果（决策）分别回填对应文档。
- `can_claim_autonomous` 恒 false 直到全部物理门 + 自主放行完成；`ship_verdict=NOT_SHIPPABLE` 不变。
- 三件事任何一件现场未过：如实记录 UNVERIFIED，不宣称可用、不手改判据真值翻绿。

## 5. 三份子包索引

- `microduck-起身现场重测准备包-2026-12-19.md`
- `microduck-PS5遥控放行准备包-2026-12-19.md`
- `microduck-决策大脑放行准备包-2026-12-19.md`
- 判据工具（自检全过，未改）：readiness 7/7、state-feasibility 13/13、
  PS5 网关 18/18、pad 探针 10/10、可行性 6/6、`check_autonomy_deployment.py` 8/8
