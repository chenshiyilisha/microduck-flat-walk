# MicroDuck 0x0B 偏移数学闭环：抓「offset_changed 假绿」

日期：2026-12-09
范围：纯离线审计真报告；零写板、零 intent、零上力。
结论：`OFFSET_MATH_CONSISTENT PASS 13 FAIL 0 UNVERIFIED 0`，`ship_verdict=NOT_SHIPPABLE` 不变。

## 1 缺口：APPLIED_FOLD_OK 不证明偏移写对

`md_rezero_fold.check_applied()` 的硬门禁是：

- `basis == "fold"` / `mode == "APPLIED"` / `negative_control == "PASS"`
- 15 行 `status == "PASS"`，逐颗 `target == FOLD_TARGETS`
- `offset_changed or already_at_target`

其中 `already_at_target = abs(pre - target) <= CALIB_TOL(2)`，而主流分支
`offset_changed=True` 只证明**偏移寄存器变了**，不证明写进去的数值正确。
真报告 `rezero-20261202-190255/md-rezero-applied-20261202-190255.json` 里
15 颗全部 `offset_changed=True`、`already_at_target=False`，于是全判 PASS——
但没有任何一条判据验证 `offset_after` 与 `pre`/`target` 的关系。

## 2 一手锚与数学闭环

`fanhao-master-20261202/tools/servo-web/feetech.py:222-228`：

> `calibrate_to`: 「0x0B 位置校准：把舵机『现在这个位置』的读数改成 value
> （不给就是中位 2048），偏移舵机自己算、自己存。」

⇒ 正确执行的必要数学关系：

```
(offset_after - (pre - target)) mod 4096 == 0
```

12-bit 单圈编码器，`sign15` 符号幅值（feetech.py:50）是同一等价类的一种代表元。
注意判的是**同余**，不是特定代表元：真报告 id=23 的 `pre=-986, target=1025`
得 `diff=-2011`，而报告 `offset_after=2085`；`2085-(-2011)=4096`，同一等价类，
不是写错。若误用"等于 canonical signed12"会假红——本工具第一版就踩了这个坑并修正。

## 3 真判结果

```
VERDICT OFFSET_MATH_CONSISTENT PASS 13 FAIL 0 UNVERIFIED 0 pose_claim=False
  offset_math_consistent: 15/15 同余自洽
  pos_after_observed: pos_after==target 8/15（INFO，不作 PASS/FAIL）
```

`pos_after` 是原始 reg56 回读，有的等于 `pre` 而不是 `target`；这属回读语义，
不作为判据，避免再造一个类似"读数与算术矛盾"的语义误判。

## 4 解释边界（重要，别拿 PASS 当零位已校准）

这份 PASS 只证明 **2026-12-02 那次写入的 EEPROM 偏移与当时 pre/target 数学自洽**。它不证明：

1. **人摆的姿是官方 fold**——`pre` 是人摆姿时的原始读数，数学闭环对任何摆姿都成立。
   趴平 / 膝贴大腿舵机 / 头颈摆正仍需物理观察。
2. **本机零位已经正确校准**——板上仍是 kissqy 样机指纹（2176/1372/1599），
   当前 `max_err≈133.6°`、`guard.ready=false`。数学自洽与"姿摆对了没"是两件事。
3. **真机能稳稳动**——物理门仍需摆姿+0x0B 重校、授权上力两步。

## 5 固化与用法

- 新工具 `.workbuddy/scripts/microduck-stable-motion/md_rezero_offset_math_judge.py`
  自检 15/15（7 组负对照：offset 改坏红 / 缺 pre UNVERIFIED / 改 target 红 /
  非 fold 红 / 同余代表元双向 / 缺文件 UNVERIFIED）。复用 `md_rezero_0x0b.py` 的
  `IDS`/`FOLD_TARGETS`，不复制常量表。
- 接入门禁 §4.68（+16）、工具台账 `rezero-offset-math`（21→22）、Skill 文档；
  全量门禁 `ALL_SELFTESTS_PASS rc=0`，判据 1949→1965。
- 证据 `.workbuddy/evidence/rezero-offset-math-20261209.json`。

以后一句话：

```
md_toolbox.py --describe rezero-offset-math
md_rezero_offset_math_judge.py --report APPLIED.json [--out OUT.json]
```

## 6 物理门

零写板、零 intent、未提交。`ship_verdict=NOT_SHIPPABLE` 不变。
真正要做仍是：人摆官方 fold 姿 → 0x0B 重校 → 断电 10 s 回读 → HOME / 五项 → 授权上力。
本工具只保证"写进去的偏移和当时读数自洽"，不替代摆姿的物理核对。
