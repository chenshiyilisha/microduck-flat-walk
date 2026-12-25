# 卸力待机闭合：S4c 真蹲下 + 权重 sha 预检（2026-12-25）

> 证据分档：**源码事实 / 配置事实 / 仿真事实 / 实机事实 / 推断**。
> 本轮零 `autonomous`、零行走 intent、零 robotd 二进制改动；`ship_verdict=NOT_SHIPPABLE` 不变。

## 1. 结论

「先坐下再卸力」在本板 HD-1910 上已真机闭合。缺口不在 `md_safe_relax.py` 的时序，而在 **sitstand 槽装的是 XL330 权重套 65D 壳**（`65d-8303fc`），它发 `policy="sit"` 却不把膝关节弯下（0.0015/0.0844 rad）。换入本板自训的 **S4c 65D/HD-1910 SitStand**（`43e1d3ea2418189e…`，同仪器 sim sit 100%）后，真机一次通过「直立 → 真蹲下 → 卸力待机」，卸力后 4.8 s 姿态恒定不摔。

## 2. 一手真机对照（control.69 v39，板 `192.168.50.216`）

| 阶段 | tilt | policy | knees rad (L/R) | torque | fallen |
|---|---:|---|---|---:|---|
| 起始（HOME 保持） | 7.50° | `held` | 0.0614 / 0.0261 | true | false |
| `robot.enable` + `robot.do sit_toggle` 后 `at_seat` | 26.87° | `sit` | **1.2793 / 1.0815** | true | false |
| `robot.relax` 后 `post` | 10.03° | `held` | 1.2655 / 1.2533 | **false** | false |
| +0.0 s … +4.0 s 稳定采样 | **10.17° 恒定** | `held` | 1.2655 / 1.2548 恒定 | **false** | **false** |

全过程 3.54 s，`elapsed_s=3.54`，`verdict=SAFE_RELAX_OK`。未触碰 30/31 号机械极限，也与官方 REST_POSITION 实测值（1.5493 / −1.4696 rad）不同——本板膝角 1.26 rad ≈ 72° 已稳定承托坐姿。

## 3. 为什么是换 sitstand 权重，而不是改 robotd / 顶 30/31 极限

- **配置事实**：`robotd/src/main.rs:2597-2620` `RestRamp.feetech=true` 明确禁用官方 `REST_POSITION`（「measured on the official robot's servos and has never been tried on HD-1910s」）；`main.rs:4455-4510` `robot.rest` 的 `can_sit` 在 HOME 保持态 `enabled=false` 下直接卸力（错误 129）。
- **总线事实**：`feetech_commissioning.rs:34-105` 的 `robot.busCommand` 只有单舵机 `move`（完成后释放该舵机力矩）、`center`、`hold-home`，没有「15 关节同步斜坡到坐姿并保持」的 RPC；单关节逐个移动会逐关节卸力，风险更高。
- **反例**：OpenMicroDuck servo-web 官方 FOLD 膝 90° 顶舵机壳、改 88° 才避让；用户早期提的「30/31 顶到头」不采用。
- **仿真事实**：S4c（1024×2000，`rise_bootstrap=4.0`，65D/HD-1910）在同仪器 `sitstand_bench` sit seated at end **100%**、refused 0%；旧 `65d-8303fc` 是 `sitstand_65d_2048s42/model_1300.onnx-export` 的 XL330 权重，`deployment_verified=false`。
- **热加载事实**：`robot.loadPolicy {slot:"sitstand", path:...}` 带契约校验并持久化，`robot.policies` + `busStatus.loaded_models.sitstand` 回读 `43e1d3ea2418189e0e8b462544c3be4a7a5fd4ce6d0885900c9b9bebc82e2f97`，`error=null`。安装器 `md65d_install_policy_board.py` 回读 `INSTALL_OK`（65/15、task `Mjlab-SitStand-Flat-MicroDuck`）。

## 4. 固化工具（板端 `/usr/local/lib/md-perception-ring/`）

1. `md_sit_relax_mode.py`（8/8 自检，sha `2cad3009…`）：
   - `--arm`：切到 S4c 并回读 sha 确认 `crouch_capable=true`；
   - `--restore`：切回 `65d-8303fc`（回滚点）；`--status` / `--dry-run` / `--selftest`。
2. `md_safe_relax.py`（9/9 自检，sha `cbab93bb…`）：在原有「`policy=="sit"` + 膝角 ≥0.60 rad」双门之上，新增 **loaded sitstand sha 白名单预检**；换回未验证权重时直接 `FAIL_CLOSED_SITSTAND_UNVERIFIED`，杜绝「policy=sit 却站着」被误判为可坐。已坐稳或已躺倒路径不受影响。

## 5. 翻案与未闭合边界（诚实口径）

- **错误 130（当场反向对照纠正）**：S4c 在役时 `md_auto_bringup.py` 三次 `stand_test` 后仍倒，我一度归因于「换 S4c 破坏起身」；随即 `md_sit_relax_mode.py --restore` 换回 `65d-8303fc` 重跑，**仍 `TIMEOUT_STILL_DOWN`（tilt 86.71°）**，故该归因被证伪，已登记复盘。
- **真未闭合项**：从「坐姿卸力后侧倒」姿态，`robot.init`（HOME_RAMP 2 s）+ `auto_recover` / 手动 `robot.do stand_test` 均不能自扶正（tilt 86.7° 或 134°→155°→91°）。这与用户已分开的第 1 类「翻身」、第 2 类「头顶地起身」同属起身策略未闭合，不在本轮「卸力待机」结论内。**不得据此宣称起身已解决。**
- **重复次数**：真机「坐下→卸力」完整成功 N=1（含 5 帧稳定采样），未做 N=3 循环（受上述侧倒姿态无法自扶正限制），不虚报可复现性统计。
- **板当前状态**：`autod=inactive`、`autonomous=false`、sitstand 槽已 `--arm` 到 S4c；机器处于躺倒卸力安全态（tilt ~74°、`torque=false`、`fallen=true`）。下次扶正到直立 HOME 后，直接运行 `python3 /usr/local/lib/md-perception-ring/md_safe_relax.py` 即可完成「坐下→卸力待机」。
