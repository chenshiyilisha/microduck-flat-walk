# MicroDuck 站立策略部署契约与上板恢复执行单（2026-12-02）

> 状态：板子已由用户断线（22:06）。本文只记录**离线已完成**的软件准备与**板子恢复后**的确定性步骤。
> 铁律：`UNVERIFIED != PASS`、`COLLECTED != PASS`、`ship_verdict=NOT_SHIPPABLE`。

## 1. 本轮实测结论（已落盘证据）

证据目录：`.workbuddy/evidence/stand-trial-20261202-2134/`

| 阶段 | 帧数 | F1 fallen | F2 gz | F3 policy | F4 gain | F5 maxerr | 结论 |
|---|---:|---|---|---|---|---|---|
| velstand（walk 槽原策略） | 108 | PASS | PASS | PASS(walk) | FAIL/设计值 | 0.2858 rad | 髋横滚被地面/手顶住 |
| alpha_stand 12 秒 | 109 | PASS | PASS | PASS(stand) | FAIL/设计值 | **0.1500 rad** | 明显改善，仍超 0.07 |
| alpha_stand 30 秒 | 269 | FAIL(106 帧) | FAIL | PASS(stand) | FAIL/设计值 | 4.5732 rad | 站不稳，后续跌倒 |

关键因果链：

1. 早先“id21 左髋横滚机械卡死”的判断**已被推翻**：离地、不碰左腿时 id21 双向微动都正常（−60→2068、+60→2093）；id11 离地从 2027→1995（目标 1991）。之前 load≈1063 是外部顶住，不是舵机坏。
2. 用户确认“一直扶着没松”，解释了 velstand 阶段 F5 失败。
3. `MODE=4` 已 15/15 生效；daemon 硬编码 `goal_speed_raw=0`（`feetech.rs:949-951`），speed=0/100/300/1000 对照证明它不是当前卡点。
4. `alpha_stand`（独立站立网络）把 F5 从 16.4° 降到 8.6°，但 30 秒后跌倒 → 需要降策略输出扰动。
5. `gain=None` 是 feetech 后端设计（`main.rs:4077`），不是故障；已加显式 `--feetech-gain` 开关，默认严格判据不变。

## 2. 板子断线前的实际改动（恢复时必须知道）

配置备份：

- `/etc/robot/robotd.toml.pre-stand-20261202`：策略槽改动前的完整备份（**也早于 scale 改动**）
- `/etc/robot/robotd.toml.pre-scale-20261202`：仅早于 `standing_action_scale` 改动

已做改动：

- `robotctl policy load stand /opt/robot/policies/releases/seed-v5/alpha_stand.onnx`
- `robotctl policy load walk /opt/robot/policies/releases/seed-v5/alpha_stand.onnx`
- 写入 `standing_action_scale = 0.5`
- 误把 sitstand 的 `deployment-contract.json` 复制到 `/opt/robot/policies/releases/seed-v5/deployment-contract.json`（**错误文件，必须删除/替换**）

因此当前 daemon 状态：`init`/`enable` 会报 `model checksum or task differs from export manifest`。

## 3. 一手校验规则（不是猜的）

`duck-control/src/deployment.rs:147-159`：

- 契约路径 = `<policy.onnx 同目录>/deployment-contract.json`
- manifest 路径 = `<policy.onnx 同目录>/manifest.json`
- `digest = sha256(policy.onnx bytes)`
- 拒绝条件：`manifest["onnx_sha256"] != digest` 或 `manifest["task"] != contract["task"]`

一手契约：`firmware/policies/stand/deployment-contract.json`，`task = Mjlab-StandUp-Rough-Backlash-MicroDuck`，`input_dim=61`、`output_dim=14`。
本地已暂存：`stage/stand-deployment-contract.json`，sha256=`5db434f4255858b88f26312e0286ed8801df94fda735e13f9f290eecbd2d17a1`。

## 4. 离线已完成的工具

1. `md_make_policy_bundle.py`
   - 输入 onnx + 契约 + 输出目录，产出 `policy.onnx` / `deployment-contract.json` / `manifest.json`
   - manifest 的 `onnx_sha256` 与 `task` 严格按一手规则生成
   - 自检 **8/8 ALL_PASS**：含改坏 sha、改坏 task、维度不符、缺 onnx 四条负对照
2. `md_verify_five.py`
   - 新增 `--feetech-gain`：显式声明后把 `gain=None` 判 `PASS_BY_DESIGN`，报告写 `gain_policy`
   - 默认严格口径一字未改
   - 12-03 补强：报告同时给 `strict_verdict` 与 `verdict_basis=FEETECH_DESIGN_EXEMPTION`，
     下游不得把设计豁免当「严格五项 PASS」；新增 `--strict-frames`（坏帧不丢弃）、
     `parse_stats` 与 `frame_integrity`
   - 自检当前 **27/27 ALL_PASS**（含默认模式 gain=None 必红、feetech 模式必绿、坏帧严格必 UNVERIFIED）

## 5. 板恢复后的执行顺序

在 `.workbuddy/scripts/microduck-stand-walk/` 下操作，口令仍只从 `.workbuddy/credentials.local.md` 进程内读取。

1. 确认在线：`ping -c 2 192.168.50.216`、`robotctl health`（期望 bus ok / IMU ready）。
2. 上传契约与生成器到板：`/tmp/stand-deployment-contract.json`、`/home/radxa/md-rezero/md_make_policy_bundle.py`。
3. 删除错误契约：
   `sudo rm -f /opt/robot/policies/releases/seed-v5/deployment-contract.json`
4. 生成自洽 bundle：
   ```
   python3 /home/radxa/md-rezero/md_make_policy_bundle.py \
     --onnx /opt/robot/policies/releases/seed-v5/alpha_stand.onnx \
     --contract /tmp/stand-deployment-contract.json \
     --out-dir /opt/robot/local-policies/alpha-stand-bundle \
     --name alpha_stand
   python3 /home/radxa/md-rezero/md_make_policy_bundle.py \
     --verify-only --out-dir /opt/robot/local-policies/alpha-stand-bundle
   ```
   两个命令都必须 `BUNDLE_OK`。
5. 切换 walk 槽：
   `robotctl policy load walk /opt/robot/local-policies/alpha-stand-bundle/policy.onnx`
   `robotctl policy list` 确认无 `error`。
6. `sudo systemctl restart robotd` → 等 4 s → `robotctl robot init` → 等 3 s → `robotctl robot enable`。
   若仍 rc=5，先读 daemon 日志，不要连续猛试。
7. 抓 12 秒：`md_capture_frames.py --seconds 12 ...`
8. 判定：`md_verify_five.py <frames> --feetech-gain --strict-frames --out <report>`。
   F1/F2/F3 应全 PASS；F4 在 `--feetech-gain` 下为设计豁免 PASS，必须同时核对
   `verdict_basis=FEETECH_DESIGN_EXEMPTION` 与 `strict_verdict`，**不能**据此宣称严格四项通过。
   只剩 F5 时按 `standing_action_scale` 继续小步调参（当前 0.5，可试 0.3/0.7，每次都备份 + 记录 sha + 抓 12 秒）。
9. 用户必须**完全松手**；否则 F5 会被外力顶住，证据无效。

## 6. 一键回滚

```
sudo cp /etc/robot/robotd.toml.pre-stand-20261202 /etc/robot/robotd.toml
robotctl policy reset
sudo rm -f /opt/robot/policies/releases/seed-v5/deployment-contract.json
sudo systemctl restart robotd
```

回滚后 walk 槽恢复原 velstand hash 目录策略，`standing_action_scale` 恢复默认。

## 7. 判据边界

- 原五项判据中 F4 是严格 `gain` 非空；本轮 feetech 后端恒 None，故默认报告仍 FAIL，只有显式 `--feetech-gain` 才判设计值 PASS。
  这是**设计豁免**而非严格通过：报告新增 `strict_verdict` 与 `verdict_basis=FEETECH_DESIGN_EXEMPTION`，两者必须一起看。
- 即使 F1–F4 全 PASS，只要 F5 > 0.07 rad 或后续跌倒，`ship_verdict` 仍为 `NOT_SHIPPABLE`。
- `COLLECTED_ONLY_NOT_PASS` 不参与五项 verdict；`UNVERIFIED != PASS`，坏帧/缺字段不得当通过。
