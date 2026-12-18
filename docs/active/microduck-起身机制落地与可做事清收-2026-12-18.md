# MicroDuck 起身机制落地 · 「能做的都做了」清收（2026-12-18 19:3x）

> 用户指令：「先把能做的都做了」。
> 边界：物理动作（起身/0x0B/走路/低压）需现场扶机放行，本轮**零物理动作**；
> 只做纯离线可落地的部分 + 只读巡检刷新。
> 铁律：`UNVERIFIED != PASS`、跨 plant 数字不互认、`ship_verdict=NOT_SHIPPABLE`。

---

## 0. 本轮做了什么 / 没做什么

| 类别 | 项 | 状态 |
|---|---|---|
| 代码落地 | 起身 P0/P1 四条 → `GetUpMechanisms.kt` 参考模型 | ✅ 已落 |
| 判据 | `ResearchCriteria` +4 条 SOURCE_ONLY | ✅ 已落 |
| 自检 | `CoreSelfTest.testGetUpMechanisms` 注册 | ✅ 1003/0 |
| 门禁 | `check_getup_mechanisms.py`（9/9 含 8 负对照） | ✅ 新建并全量发现 |
| 验证 | 全量门禁 ALL_PASS + assembleDebug | ✅ BUILD SUCCESSFUL |
| 只读 | 板 19:28 巡检证据刷新 | ✅ 已落盘 |
| 证据 | `getup-landing-20261218.json` | ✅ 已落 |
| **物理** | 起身 / 0x0B / 走路 / 低压 | ⛔ **未做，等你现场放行** |

---

## 1. 落地四条机制（全部 SOURCE_ONLY 参考模型）

| 编号 | 机制 | 一手来源 | 关键判定 |
|---|---|---|---|
| A1 | 跨 plant 诚实口径 | 官方 velstand 恢复率 = xl330 仿真 | 来源 plant≠目标 plant ⇒ 不可判定；92% 不得冒充本板 hd1910 |
| A2 | up-for-a-while 起身判据 | autod `getup.rs` hold=1s | `fallen=false` 连续 ≥1s 才算成功；单帧 upright=回弹不算 |
| A3 | 自愈看门狗 | autod `getup.rs` timeout5s/cut2s | WAITING→RESET→GOT_UP / GAVE_UP latch 不再重试 |
| A4 | 蒸馏门控 + 四姿态课程 | TurinTech PR#54（未合并/仿真）+ standup cfg:704-718 | 倒地帧只在低角速度才克隆 stand expert；face-up 课程后期引入 |

**性质**：全部是`REF_` 阈值 + 调用方传入，**零硬编码本机定值**；每条正向断言配负对照。
它们验证的是「机制骨架理解对不对」，不是「这些阈值适合本板」。

---

## 2. 验证结果（都真跑了）

- `check_getup_mechanisms.py`：**9/9**（1 正对照 + 8 条篡改负对照：
  删现场标注 / 跨 plant 闸门 / 1s 判据 / GAVE_UP latch / 蒸馏门控 / ON_DEVICE 升格 / 自检注册 / 恒真占位 —— 改坏必红）
- core 真编译真自检：**1003 passed, 0 failed**（上轮 971，+32）
- 全量门禁：**VERDICT = ALL_PASS**，新脚本已被动态发现
- `assembleDebug`：**BUILD SUCCESSFUL**（显式 `JAVA_HOME=E:/软件工具/OpenJdk17`）

### 两个环境坑（都定位到了，不是代码问题）
1. 默认 `JAVA_HOME` 指向 `jre-17.0.21...`（只有 JRE 无 javac）⇒ Gradle 报 `does not provide JAVA_COMPILER`。
   显式指向 `E:/软件工具/OpenJdk17` 即编译成功。以后 APK 编译用这个 JAVA_HOME。
2. 一度自检 1002/1：我在判据描述里写了「非 PASS」字样，触发了已有负对照
   「判据清单不含 PASS/FAIL 字样」。改成「不可判定」后 1003/0。负对照真的在守门。

---

## 3. 板 19:28 只读巡检（刷新证据）

hostkey 锚逐字匹配，仍是同一块板 `192.168.50.216`。

| 项 | 读数 | 判读 |
|---|---|---|
| healthy | true | 系统层健康 |
| 电压 | **7.854V** | 较早上 8.016V 下降，仍 ≥7.2V 门槛，但物理动作前须复测 |
| 姿态 | `policy=held fallen=true limp=true` | 侧躺未上力，正是起身测试起点 |
| 手柄 | `pad none paired` | 走路阶段 C 硬阻塞 |
| 证据 | `board-online-reinspect-20261218/reinspect-1928.txt` | 7778 字节一手回执 |

---

## 4. 剩下必须你现场放行的（我没碰）

按 `microduck-带身体上线四项物理闭环准备卡-2026-12-18.md`：

- **A 起身**：人扶机 → `robot init` → `robot enable` → `robot do stand_test`；判定走 A2 的 1s hold 口径
- **B 0x0B 断电持久性**：现场物理断电 ≥10s（SSH 会断），用 `--verify-persist` 回读
- **C 走路**：先配对手柄（现 `none paired`），再人扶给速度 + `duck_rec_walk.py` 录帧
- **D 低压触发**：现场配合放电

电压较早上偏低，建议物理动作前先复测；起身/走路都要求电压 ≥7.2V 且人扶。
准备好后说「放行 A/B/C/D」，我按准备卡执行远程部分。

---

## 5. 交付物

- 参考模型：`microduck-android-app/core/src/main/kotlin/io/microduck/app/core/GetUpMechanisms.kt`
- 门禁：`microduck-android-app/tools/check_getup_mechanisms.py`
- 证据：`.workbuddy/evidence/getup-landing-20261218.json`
- 一手深研：`docs/active/microduck-自动站起来深研-一手机制与本项目落地-2026-12-18.md`（前一轮）
- 一手证据：`.workbuddy/evidence/autonomous-getup-deep-dive-20261218.json`（前一轮）

`ship_verdict = NOT_SHIPPABLE`（未做物理闭环，不因参考模型/门禁全绿而翻案）。
