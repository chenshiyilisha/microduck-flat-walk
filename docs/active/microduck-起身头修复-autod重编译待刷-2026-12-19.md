# 起身头修复：autod recovery 门控改动 + 重编译（待刷板）

_2026-12-19。用户授权"直接改 autod 的 recovery 门控，重编译刷板"。代码改动、单测、aarch64 编译均已完成；刷板卡在板子离线（192.168.50.216 不通）。本文记录改动、产物、回滚路径与待办。_

## 1. 改了什么（最小改动，3 处）

工作树：`.workbuddy/evidence/autod-switchsource-20261217/ws-main`（**板上 binary 5cdbaf25 的源码**，编译冒烟已验证同源——未改代码时编出 sha 正好等于板上）。备份：`autod/src/main.rs.pre-getuphead-20261219`。

1. **recovery 门控**（main.rs:1065）：`if !matches!(recovery, Recovery::Idle)` 的 `sleep_rest; continue` 前，插入每 tick 发一个 `RobotHead(getup_head_intent())` notify。起身期 brain 被 suspend，此前 head intent 冻结在摔倒前的（可能低头的）值；VelStand 用 `head_pose_tracking w=2.0` 跟随该冻结值 → 头全程低着。
2. **辅助函数** `getup_head_intent()`：返回 head_pose 四轴全 0、`alpha=None`。head_pose 是**相对 HOME 的 delta**，0 = 训练好的 +20° 抬头位；in-distribution、且 0 在 Flip/Direct 两种符号下不变（**不依赖 --head-pitch-sign**）。
3. **单元测试** `getup_head_intent_is_neutral_and_sign_independent`：验证四轴零、alpha=None、符号无关（负对照）。

**为什么不改符号旗标**：核查已证（见 `microduck-起身头抬不起来-核查纠偏-2026-12-19.md`）起身期 brain 根本不发 head intent，符号翻转不参与；冻结值本身是 Chill/LookAround 的随机/负值。真正的修复是起身期持续发中性 intent，让策略把头拉回 HOME 抬头位。

## 2. 验证结果

- x86 单测：`cargo test -p autod --offline` **46 passed / 0 failed**（原 45 + 新增 1）；新测试单独跑 `getup_head_intent` 通过。
- aarch64 交叉编译：`cargo board -p autod --offline`（`PATH=/root/.local/opt/zig-0.17.1:$PATH`）Finished，ELF64/AArch64，含 `--autonomous-source`/`head-pitch-sign` 两标志。
- 新 binary sha256：`2751127ed53d717c797499cc5129ddb2e299818ae6d3b3ac9905391118018fd8`（3,735,528 B）
- 产物持久化：`.workbuddy/evidence/autod-getuphead-20261219/autod-aarch64-release`

## 3. 回滚路径（齐备）

- 板上原 binary：`/opt/robot/autod/autod` sha `5cdbaf25…`（不会丢，刷板脚本先备份为 `.pre-getuphead-5cdbaf25`）。
- 本地同源回滚源：`autod-switchsource-20261217/ws-main/target/…/autod` 与 `.workbuddy/evidence/deploy-prep-20261217/autod-aarch64-release`，均 sha `5cdbaf25…`。
- 源码回滚：`main.rs.pre-getuphead-20261219`。
- 回滚 = 换回 `5cdbaf25…` binary 并 `systemctl restart autod`。

## 4. 待办：刷板（卡在板子离线）

- 现象：`ping 192.168.50.216` 网关回复"无法访问目标主机"，SSH 22 超时；本机 192.168.50.106、网关 .1 正常。换电池后板子 WiFi 掉线/断电，需物理恢复。
- 刷板脚本已备好：`.workbuddy/evidence/_ssh_helper/flash-autod-getuphead.sh`（备份→原子装新→sha 校验→重启 autod→确认 flag）。
- 待板子上线后执行顺序：
  1. `scp` 新 binary 到板 `/tmp/autod-getuphead-2751127e`（sha 校验 `2751127e…`）；
  2. 板上 `bash flash-autod-getuphead.sh`；
  3. 确认进程命令行仍含 `--head-pitch-sign direct` 与 `--autonomous-source board`；
  4. 停服直读 id30/31 验证起身期 head goal 为抬头位（真正判据）；
  5. 目视鸭子自然放倒→起身，确认头抬起。
- ⚠️ 刷板会重启 autod → autonomous 开关与 policy 需重新下发（`robot.autonomous {active:true}` + `robot.enable {on:true}`），操作前确认手扶/鸭子姿态安全。
