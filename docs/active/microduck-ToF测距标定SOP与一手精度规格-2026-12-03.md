# MicroDuck ToF（VL53L5CX）测距标定 SOP（2026-12-03）

_状态：工具链已就绪并自检全绿；**真机标定 UNVERIFIED**——当前中心区零有效测距，需先摆已知距离靶。_
_铁律：`UNVERIFIED != PASS`、`COLLECTED != PASS`；判据独立于被测值；一手规格见 `.upstream/vl53l5cx-datasheet-20261203/SOURCE.md`。_

## 1. 能做什么 / 不能做什么（先划边界）

- **不能**：ST 官方 NVM 工厂标定（offset/xtalk）。tofd 只服务 `tof.stream` / `head_imu.stream`（一手 `tof/src/main.rs:742` "and nothing else"），没有暴露 ST ULD 的 calibration API，也没写 NVM 的 IPC。
- **能**：用已知距离靶做**应用层精度验证 + 补偿拟合**（多个距离点最小二乘拟合 `measured = a·true + b`，给出 `true_est=(measured−b)/a`）。补偿系数供上层应用使用，不写入传感器。

## 2. 一手精度规格（唯一判据来源）

datasheet Table 21，**8×8 15 Hz continuous**（tofd stream 应答 `rows=8 cols=8 hz=15`）：

| 距离 | 靶 | 暗光 (0 klx) | 环境光 (5 klx) |
|---|---|---|---|
| 20–200 mm | Gray 17% | ±15 mm | ±15 mm |
| 201–4000 mm | White 88% | ±5% | ±8% |
| 201–4000 mm | Gray 17% | ±5% | ±11% |

- 量程（Table 17/18, inner zone, 8×8 15 Hz）：白靶暗光典型 3500 mm / 环境光 1100 mm；灰靶暗光 1300 mm / 环境光 800 mm。超量程的靶距判 `PRECONDITION_FAIL`。
- **厘米口径**（与人沟通用 cm，工具参数仍为 mm）：白靶暗光上限 350 cm / 环境光 110 cm；灰靶暗光 130 cm / 环境光 80 cm；20–200 mm 近档即 2–20 cm，容差 ±1.5 cm。
- 测试条件：靶填满 100% FoV、Munsell 白 88%/灰 17%、23 °C、无盖玻璃、2.7 sigma、默认标定数据。
- 温度漂移 0.05 mm/°C（周期 autocalibration 后），不同温度不混拟合。
- **status 判据**：ST 官方 `0=NO UPDATE`（无效）、`5=RANGE COMPLETE`（100%）、`9=MERGED PULSE`（50%）、`255=NO TARGET`（空）。tofd `STATUS_VALID=[5,9]` 正确；status=0 附带的 5–13 mm 是未更新残留，**不能当测距**。

## 3. 当前障碍（2026-12-03 实测，必须从这条开始）

从触点测试证据 `touch-run-after-fix-20261203.log` 离线分析：

| 区 | status 分布 | 有效测距 |
|---|---|---|
| 中心 4×4（128 样本） | status=0 ×127 + status=4 ×1 | **0 个** |
| 全 64 区（512 样本） | status=5 ×84（中位 6 mm）、status=0 ×417、其它 ×11 | 84 个，但都极近（3–432 mm） |

结论：传感器正前方贴着东西（中位 6 mm）或被遮挡，中心区从未拿到有效测距。
**现在直接跑标定必然 `UNVERIFIED`（samples=0），这不是工具 bug，是物理摆放问题。**

## 4. 摆靶要求（用户操作，逐条确认）

1. **清遮挡**：先把 ToF 模块正前方 20 cm 内的东西移开（手、线、桌面、机身）。重新跑一次采集，确认中心 4×4 出现 status=5/9。
2. **正对靶**：靶面正对传感器光轴（模块正面，非斜角），中心 4×4 落在靶内。65° 对角 FoV，靶太小边缘区会落到背景——判据只看中心 4×4，靶至少覆盖中心视场。
3. **靶材**：白纸（近 88%）或中性灰卡（17%）；记录 target=`white` / `gray`。
4. **靶距**：从 datasheet 量程内选 3 个点，建议 **20 / 40 / 70 cm**（= 200 / 400 / 700 mm，白靶暗光/室内光）。用尺子量**传感器光学中心到靶面**，记录到 cm；写进 `--true-mm` 时换算成 mm（20 cm → 200）。
5. **光照**：记录 `dark`（关灯/遮光）或 `ambient`（正常室内光）。不要用强直射日光灯照靶面。
6. **稳定**：采集时靶和传感器都不要动；每点采 30 帧取中位数。

## 5. 工具用法（口令只走 stdin，MD_HOST 覆盖 IP）

准备：`PY=/e/WorkBuddy/.../microduck-software/.venv-mjlab/Scripts/python.exe`（paramiko 只在这个 venv）。
先跑门禁：`bash .workbuddy/scripts/microduck-tof-wire/selftest_calib.sh`（应 `ALL_CALIB_SELFTESTS PASS`, rc=0）。

每摆一个靶距跑一条（真值外部注入，板上脚本不知道真值）：

```bash
printf '<口令>\n' | MD_HOST=192.168.1.102 $PY .workbuddy/scripts/microduck-tof-wire/md_tof_calib.py \
  --true-mm 200 --target white --ambient dark --frames 30
```

- 输出 `tier`：PASS（误差≤datasheet 容差）/ FAIL（超差）/ UNVERIFIED（样本不足/无真值）/ PRECONDITION_FAIL（帧结构坏/超量程/正对照缺失）。
- 每个 PASS 点自动追加到 `.workbuddy/evidence/tof-calib-20261203/points.json`（含 measured_mm 中位数）。
- 三点采完做拟合：

```bash
$PY .workbuddy/scripts/microduck-tof-wire/md_tof_calib.py --fit
```

输出 scale / offset_mm / 各点残差；残差都落在对应点容差内才算线性模型可用，否则标 `UNVERIFIED` 不硬套。

## 6. 自检覆盖（14 条判据 + runner CLI + 6 条静态守卫）

- 正对照：白靶 500 mm PASS、近档 100 mm PASS。
- 负对照：远距超差 FAIL、近档 ±15 mm 边界 FAIL、灰靶环境光档 FAIL、无真值 UNVERIFIED、超量程 PRECONDITION_FAIL、坏帧 PRECONDITION_FAIL、有效区不足 UNVERIFIED、非法 status UNVERIFIED。
- 拟合格：二点拟合 scale/offset 正确、单点拒绝拟合。
- 元负对照：把近档容差改大 → 超差点应被误放行（证明测试敏感）。
- 静态守卫：禁 8-bit `0x52` 回退、禁精度档改成 4×4/autonomous、禁板上脚本含真值字段、指纹锚一致。

## 7. 边界与状态

- 这是**应用层标定**，不是工厂 NVM 标定；补偿系数不写传感器。
- 靶未摆好前 `ship_verdict=NOT_SHIPPABLE` 不变；ToF 触点测试已 `FULL_PASS`，但测距标定 `UNVERIFIED`。
- 板子 `192.168.1.102` sshd 对短时间连续连接会节流（banner reset），失败时先 ping + 端口探活再重试，不当成板子故障。

## 8. 近场异常排障（2026-12-03 19:00 真机）

现象：20 cm 靶探测 `samples=0`，中心 4×4 全 status 0/4；第 0–1 列 status 5 且距离 14–23 mm（1.4–2.3 cm），部分区 status 13。

- **不是算法缺失**：`distance_mm`/`status` 都是 VL53L5CX 内部直方图算法给的；工具只读、按 ST 有效码判。status 0 = NO UPDATE（附带距离是残留，不可用）；status 13 = 次级目标/数据不一致；status 5 才是 100% 有效。
- **左边不是背景**：背景是上/下缘 244–413 mm（24–41 cm）那批；1.4–2.3 cm 是近场回波。
- **ST 一手解释**：AN5856 原文 "crosstalk pulse appears close to zero distance/delay"，且串扰增加 "Ranging nonlinearity / Ranging standard deviation"；ST 社区称盖片串扰会产生 "ghost image"（被当成合法近距离目标）。`air gap >0.7 mm` 需 gasket、`100 kcps/SPAD` 是上限。资料全文与逐条出处见 `.upstream/vl53l5cx-near-field-troubleshooting-20261203/SOURCE.md`。
- **两候选**：①靶实际离窗口约 2 cm（量错参考点）；②窗口保护膜/盖片/近处排线产生串扰。区分方法：靶完全移开、窗口前 30 cm 清空后重抓 10 帧——近距回波消失=①，仍在=②。
- **不做传感器级标定**：tofd 无 NVM/xtalk 标定 IPC；只做应用层补偿。

### 8.1 区分实验实测（2026-12-03 19:14，靶移开 + 窗口前 30 cm 清空）

证据：`.workbuddy/evidence/tof-calib-20261203/probe-1914-clear.json`（10 帧原始 8×8），对照 `probe-1902.json`（此前 20 cm 靶探测）。两次都 `FINGERPRINT` 匹配、`CALIB_CAPTURE frames=10 acked=0x18,0x6A,0x29`，判定均 `UNVERIFIED / too_few_valid_zones:0`。

| 区域 | 清空前（status5/9 有效样本数 / 中位距离） | 清空后 | 结论 |
|---|---|---|---|
| 第 0 列第 0–5 行 | 10/10 帧有效，14–23 mm | **10/10 帧有效，14–23 mm** | 近场回波**没有消失** |
| 第 1 列第 2–4 行 | 10/10 帧有效，21–24 mm | **10/10 帧有效，19–21 mm** | 同上 |
| 上/下缘 | 244–413 mm（24–41 cm） | **全部消失** | 这批才是随靶/现场布置变化的可变回波 |
| 中心 4×4 | 0 有效 | 0 有效 | 仍然没有有效测距 |

**判定：候选②成立**——近场回波来自固定遮挡/盖片或串扰，不是靶放得太近。后续先做物理排查（保护膜是否撕掉、窗口前排线/扎带/结构件、盖片 air gap 与 gasket），清掉后重跑探测；在中心 4×4 出现有效测距前不做标定采点、不写任何配置。

**19:33 用户补充：没有膜，只有黑色盖子；经确认「全黑无孔、不透光」。** 按 ST AN5856 一手判据（见 `.upstream/vl53l5cx-near-field-troubleshooting-20261203/SOURCE.md` §7）：盖片黑/不透光外观本身正常，但必须有发射/接收开孔或 940 nm 透射率 >87%；纯不透光无孔会把 VCSEL 光与回波全挡住。这正好解释本板现象：光打在内侧盖片上直接返回 ⇒ 稳定 14–23 mm 假近目标，中心 4×4 无目标回波。**根因收敛为不透光黑盖，不是传感器、不是靶距、不是我方算法。** 处置：若盖子可无损取下，先拆盖重探；否则更换符合 AN5856 的盖片（940 nm 透射率 >87%、两个圆孔、air gap <0.4 mm 无 gasket 或 >0.7 mm 加不透光 gasket）。未写任何配置。

**19:47 拆盖重探已确认（根因坐实）**：证据 `probe-1947-nocover.json`，指纹 MATCH、10 帧、ACK 正常。与带盖对比：

| 指标 | 带盖清空（19:14） | 拆盖后（19:47） |
|---|---|---|
| ≤10 cm 近场有效区 | 9 个区 ×10/10 帧（14–23 mm） | **0 个** |
| 每帧有效区 | 9 | **32–39** |
| 中心 4×4 有效区 | 0 | **10/16**，中位 710–1371 mm |

拆盖后测到的是室内背景（约 65 cm–1.7 m），工具判 `FAIL err=+552mm` 是因为真值参数仍是 200 mm 而靶未摆（当时窗口前按要求清空），**不是传感器精度失败**；该点写入独立探测文件，正式 `points.json` 仍为空。下一步：在窗口光学中心正前方真正 20 cm 摆白靶（A4 以上填满中心视场），重跑正式采点。

### 8.2 正式 20 cm 采点 PASS（19:50）

命令：`--true-mm 200 --target white --ambient dark --frames 30 --points .../points.json`，指纹 MATCH、ACK `0x18/0x6A/0x29`。

- 工具判定：**PASS**；`valid_frames=30`、`valid_zones=480`、`measured=206 mm`、`err=+6 mm`、`tol=±15 mm`（±1.5 cm）。
- 独立交叉核对：中心 4×4 共 **480/480** 个有效样本，中位 **206 mm**、范围 189–215 mm、均值 204.9 mm —— 与判定一致。
- 落盘：`points.json` 第 1 点 `{"true_mm":200,"measured_mm":206,"tier":"PASS",...}`。
- 待办：让用户把靶移到 **40 cm / 70 cm** 各跑 30 帧，三点齐后执行 `md_tof_calib.py --fit` 拟合 scale/offset；在此之前测距标定仍为「一点 PASS、整体 UNVERIFIED」。
- **重要边界**：本次是**拆盖裸传感器**标定；装回任何盖片（包括合规 IR-pass）后串扰/透射率会变，必须重做三点标定或至少重跑 20 cm 验证，不能把裸传感器系数直接套到带盖状态。

### 8.3 正式 40 cm 采点 FAIL（19:53，待重摆）

- 工具判定：`tier=FAIL`，`valid_frames=30`、`valid_zones=450`、`measured=369 mm`、`err=-31 mm`、`tol=±20 mm`；点已落盘为第 2 点（FAIL 也保留，不掩盖）。
- 逐格诊断：中心 4×4 的 30 帧里 **450/480 有效**，但下半部被近物污染——第 5 行第 3–5 列中位 288/260/36 mm，第 6–7 行整行 18–33 mm（30/30 帧全有效）；上半中心（第 2–4 行 × 第 2–5 列）中位 **386 mm**、均值 365.8 mm，接近 40 cm。
- 对照 20 cm 点：下半行同样是近距（第 7 行 32–89 mm），但当时中心 4×4 未被侵入，故判定 PASS。
- **判定**：不能据此说传感器精度坏。两个待排除因素：①靶/支架/桌面/手在传感器下半视场 1–3 cm 处，把中心中位数拉低；②真值参考点仍量错，实际靶距约 38.6 cm。先清近物、从光学中心重量 40 cm 后重采；**不改判据、不手工改真值凑 PASS**。

**19:56 清近物后重采 40 cm：PASS（第 3 点）**。`measured=419 mm`，`err=+19 mm`、`tol=±20 mm`（**贴边通过**），`valid_zones=475/480`；中心 4×4 中位 419 mm、范围 399–917 mm；下半视场近物已消失（第 6–7 行变为 800–1360 mm 背景）。第一次 FAIL 点（369 mm）保留在 `points.json` 不删除；`compute_fit()` 只按 `tier==PASS` 过滤，不会把 FAIL 点混进拟合。待 70 cm 点采完后 `--fit`。

### 8.4 三点标定收口（19:59，裸传感器）

| 点 | 真值 | 实测 | 误差 / 容差 | 判定 | 有效样本 |
|---|---|---|---|---|---|
| 1 | 200 mm | 206 mm | +6 / ±15 mm | PASS | 480/480 |
| 2（首次） | 400 mm | 369 mm | −31 / ±20 mm | FAIL | 450/480 |
| 3（重采） | 400 mm | 419 mm | +19 / ±20 mm | PASS（贴边） | 475/480 |
| 4 | 700 mm | 718 mm | +18 / ±35 mm | PASS | **76/480（靶偏小，中心 4×4 只覆盖约 2.5 区/帧）** |

`md_tof_calib.py --fit` 结果（`fit-20261203.json`，total=4 / usable=3）：

```
scale = 1.0218421052631579
offset_mm = 4.868421052631599
residuals_mm = [-3.24, +5.39, -2.16]
max_abs_residual_mm = 5.39
compensate: true_est = (measured - offset_mm) / scale
```

**结论**：三点最小二乘残差全部小于各点容差，线性补偿模型可用；最大残差 5.39 mm。70 cm 点样本偏少（A4 靶在 70 cm 只覆盖中心 4×4 的一部分），若要更强证据可用 A2/A3 靶重采该点。**状态**：ToF 测距精度＝裸传感器三点标定 PASS（应用层补偿，不写传感器）；装回任何盖片后必须重做。`ship_verdict=NOT_SHIPPABLE` 不变。

### 8.5 原黑盖装回后复现（20:02，标定结果立即失效）

用户确认装回的是**原来那个全黑无孔盖**。10 帧探测 `probe-2002-coverback.json`：指纹 MATCH、`too_few_valid_zones:0`；每帧有效区 12–13（拆盖时 32–39）；≤10 cm 近场假目标 9 个区 ×10/10 帧（6–12 mm，比带盖首次的 14–23 mm 略近，装回后间隙变了）；中心 4×4 **0 有效**（拆盖时 80/160）。

**判定**：黑盖挡光导致测距能力回退，20/40/70 cm 三点标定系数（scale 1.02184 / offset 4.87 mm）**对当前带盖状态不适用，不得使用**。三条出路：①测量时保持拆盖（注意防尘）；②换 AN5856 合规 IR-pass 盖片后重做三点；③保留黑盖则 ToF 测距标 `BLOCKED_BY_COVER / UNVERIFIED`。未写任何配置。

**20:28 用户补充「这就是自带的盖子」→ 定性勘误**：查到 ST 员工 Anne BIGOT 原话（SOURCE.md §8）：**"This liner is put to protect the sensor from soldering. To use the sensor, you have to remove the liner. If you use the sensor with it, it explains your faulty measurements."** 且 **"the physical infrared filter is inside the sensor"**、不带 liner **"safe, no worry"**；Adafruit/SparkFun 板卡文档同样要求首次使用前撕掉保护贴/真空膜。⇒ 这个黑盖是**出厂焊接/运输保护 liner，不是设计上的 cover glass**，取下才是正确使用状态；不需要买新盖片“恢复功能”。只有需要防尘/机械防护时才加 AN5856 合规盖片并重做标定。此前 §8.5 把它按“不合规盖片”表述偏重，以此勘误为准。

## 9. 上板一键编排已加拆盖硬门禁（2026-12-04 离线）

`md_onboard_runbook.py` 在 `tof_touch` 与 `tof_calib` 之间新增 `tof_cover_probe`：给 `--true-mm` 时先跑 10 帧 ToF 探针（独立写 `cover-probe.json`，不污染正式 `points.json`）。

- 探针 verdict `PASS/FAIL` = 传感器确有有效测距（FAIL 只是当时未摆靶），才允许进正式标定；
- 探针 `UNVERIFIED / too_few_valid_zones:0` = 出厂 liner 未拆或窗口被挡，结果写 `blocked_reason=BLOCKED_BY_COVER_OR_NO_TARGET`，**无条件硬停，不跑 30 帧正式采点**（与 `--stop-on-fail` 无关）；
- 自检 13/13（新增负对照 `neg_cover_probe_blocks_calib`：探针改坏 ⇒ 正式标定脚本一次都不被调用）；统一门禁 `ALL_SELFTESTS_PASS`，工具判据 **391→392**。
- 顺手修了文档里 `--with-calib` 的错参数（CLI 实际只有 `--true-mm`）。

离线门禁全量重跑：站立/走路 `ALL_SELFTESTS_PASS` rc=0；ToF `ALL_CALIB_SELFTESTS PASS` rc=0；安卓统一 `VERDICT = ALL_PASS` rc=0（core 811 项）。**板子不在线，#113/#141 HOME+五项与 WebRTC 真机对拍仍 BLOCKED；`ship_verdict=NOT_SHIPPABLE` 不变。**
