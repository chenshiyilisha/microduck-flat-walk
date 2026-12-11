# MicroDuck MJCF 两派碰撞模型验证与 include 对齐

日期：2026-12-01　｜　范围：离线本机（`.venv-mjlab`，mujoco 3.7.0 + numpy 2.5.4）　｜　线上状态：未改动

## 1. 为什么做这件事

上一版作业单在验证 IMU 校零工具链时发现仓库里有两派 md5 不同的 `scene_backlash.xml`，当时只验证了校零用途、把训练/碰撞仿真用途标成"未验证，不由此推论"。本次把这两件事补齐：

1. 查清两派模型的**真实差异**（不是只看 scene 文件第 2 行）；
2. 验证**训练 / 碰撞仿真用途**下两派是否等价（判据独立于校零脚本）；
3. 按用户要求把 venv 那份的 include 目标改成 allcollisions，对齐实际部署策略的训练模型。

## 2. 结论速览

| 项 | 结论 |
|---|---|
| 两派 scene 文件差异 | 仅第 2 行 `<include>` 不同，其余逐字相同 |
| 校零用途（`sim_home_tilt.py`） | **对 include 不敏感**：两派输出逐字节一致；改后复测冒烟+负对照仍 PASS |
| 碰撞仿真用途 | **高度敏感**：碰撞 geom 11→70、接触对 2→4、接触力 0.0048→1.93 N（400×） |
| 训练模型归属 | 一手源码确认 VelStand 用 `robot_allcollisions_backlash.xml`，我们部署的正是 VelStand-Rough-Backlash |
| 本次改动 | venv `scene_backlash.xml` include 改为 allcollisions；md5 `97117a3d…`→`8cc32bff…`；改前备份留存 |
| 回滚 | 备份文件在同目录，cp 回来即可 |

## 3. 关键发现：三份文件，不是两派那么简单

`scene_backlash.xml` 两派只差第 2 行 include：

- `97117a3d…` 派（venv / hf / hd1910m / develop）→ `robot_groundcontact_backlash.xml`
- `8cc32bff…` 派（playground / playground-desk-climb / replica-training / out-builds）→ `robot_allcollisions_backlash.xml`

但 include 指向的 `robot_allcollisions_backlash.xml` **同名不同内容**：

| 文件 | 大小 | md5 | ngeom | 碰撞 geom | exclude |
|---|---|---|---|---|---|
| venv `robot_groundcontact_backlash.xml` | 34,991 B | `0a7f2033…` | 81 | 10 | 0 |
| venv `robot_allcollisions_backlash.xml` | 45,107 B | `28d9bf8f…` | 140 | 69 | 1 |
| playground `robot_allcollisions_backlash.xml` | 34,985 B | `9c01c07d…` | 82 | 11 | 0 |

🔴 **最重要的坑**：一开始我只对比"venv scene vs playground scene"，得到"结构指纹完全一样、两派可互换"的结论——**这个结论对本次改动是错的**。因为用户要求的是把 **venv 那份**的 include 字符串改成 allcollisions，在 venv 目录里命中的是 **45KB 全碰撞版**，不是 playground 的 35KB 旧版。"playground 那份"只是提供了一个 include 写法，不是提供 allcollisions 文件内容。

如果当时按"两派可互换"直接改，会漏掉这次真正的模型变化。教训：**"按名字/标签挑子集"是自造权威；同名文件必须核 md5 + 大小 + 结构指纹，绑一手路径**。

## 4. 一手依据：为什么选 allcollisions

1. **本地训练注册源码**（`.upstream/microduck_rl-develop/src/mjlab_microduck/tasks/__init__.py:239, 259-260`）：
   ```
   # VelStand → robot_allcollisions_backlash.xml, StandUp → robot_groundcontact_backlash.xml.
   ("Mjlab-VelStand-Rough-Backlash-MicroDuck", ..., _BL_ALLCOLLISIONS)
   ```
   `_BL_ALLCOLLISIONS = MICRODUCK_ALLCOLLISIONS_BACKLASH_ROBOT_CFG`（`:255`）。我们部署的 self-trained 模型 task 正是 `Mjlab-VelStand-Rough-Backlash-MicroDuck`，训练时用的是全碰撞模型。

2. **一手 upstream-status.json:8388**（`.upstream/replica/docs/`）：
   > Current RL registration uses robot_allcollisions_backlash for VelStand, while scene_backlash includes robot_groundcontact_backlash; shared backlash family does not mean byte-identical training model.

3. **一手执行器选型文档**（`actuator-selection.en.md:141, 208-209`）：回差模型 `robot_allcollisions_backlash.xml` 每个舵机串一个 `passive_*_backlash` 铰链，模拟 ±1.0° 齿轮间隙。

4. **网络二手资料**（whatled.com《Microduck 碰撞模型设计》，2026-10-05）：讲五派碰撞模型分工（walk 剥离躯干/头部碰撞、groundcontact 精选地面接触部位、allcollisions 全零件碰撞、backlash 变体加 passive 铰链）。⚠️ 其中"allcollisions 没有任何任务在用"的说法**与上面一手源码直接矛盾**，按项目铁律以一手为准，不采信这条。

## 5. 验证方法与结果

工具：`E:/tmp/verify_include_swap.py`（内存里拼 scene 外壳 + 两种 include，MuJoCo 真加载 + STAND 关键帧原地 20 步），`E:/tmp/verify_mjcf_collision.py`（scene 级指纹）。判据全部来自 MuJoCo 模型本身，不复用 `sim_home_tilt.py`。

### 5.1 碰撞仿真 / 训练用途（真实改动效果）

| 判据 | A 当前 venv(groundcontact) | B 改成 venv allcollisions(45KB) |
|---|---|---|
| nq / nv / nbody / njnt | 35 / 34 / 16 / 29 | 同（运动学与质量不变） |
| mass | 0.7372 kg | 0.7372 kg |
| **ngeom** | 82 | **141** |
| **碰撞 geom (contype=1)** | 11 | **70** |
| **exclude 接触对** | 0 | **1**（jaw/neck 幽灵接触排除） |
| **STAND 接触对峰值** | 2 | **4** |
| **STAND 接触力峰值** | 0.0048 N | **1.9321 N（400×）** |

接触力 1.93 N 不是 bug——venv allcollisions 文件第 82-92 行有一段注释明写：jaw 闭链机构把下颌/头壳网格压进 neck_pitch 支架 2-4.5mm，**每个姿态都是永久幽灵自接触**，所以用 `<exclude body1="neck_pitch" body2="jaw_soft"/>` 排除。没有这条排除时，全碰撞模型会在头颈处凭空产生约 2 N 的自接触力——这正是"全碰撞模型噪音大、训练难收敛"的具体体现。

**负对照成立**：判据从 11→70、0.0048→1.93，随改动显著变化，不是恒输出假绿。

### 5.2 校零用途（对 include 不敏感）

`sim_home_tilt.py` 只读 STAND 关键帧 + 关节 + ankle body 正运动学，gravity 来自输入 JSON **而非碰撞模型**，所以：

- 改前/改后、两派 scene 的中性输入冒烟输出**逐字节一致**；
- 负对照（gravity 改前倾 9.79°）两派都同步输出 `+9.79°`；
- 改 include 后复测冒烟 + 负对照仍 PASS。

⇒ 本次 include 改动**不影响 IMU 零点校零结果**，作业单校零流程照旧。

## 6. 本次改动记录

- 文件：`microduck-software/.venv-mjlab/Lib/site-packages/mjlab_microduck/robot/microduck/scene_backlash.xml`
- 改动：第 2 行 `robot_groundcontact_backlash.xml` → `robot_allcollisions_backlash.xml`
- md5：`97117a3dbf787dd7221734b4cb76bb42` → `8cc32bff1a5a9268fad9dbb2cb62cff1`
- 备份：同目录 `scene_backlash.xml.bak-before-allcollisions-20261201`（md5 `97117a3d…`，改前原样）
- 改后验证：MuJoCo 真加载 PASS（141 geom / 70 碰撞 / 1 exclude / 质量不变）；校零脚本冒烟 + 负对照 PASS
- 附带效果：改后 scene md5 恰好等于 playground 那份（因为两份 scene 除 include 行外逐字相同），但**加载的是 venv 的 45KB 全碰撞版**，碰撞模型与 playground 的旧版不同——不是"变成了 playground 模型"。

### 回滚命令

```bash
cd /e/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Lib/site-packages/mjlab_microduck/robot/microduck
cp -a scene_backlash.xml.bak-before-allcollisions-20261201 scene_backlash.xml
md5sum scene_backlash.xml   # 应回到 97117a3dbf787dd7221734b4cb76bb42
```

## 7. 边界与未验证项

- **真机站立 / 走路是否因对齐训练模型而改善**：未验证。本次只是让仿真侧碰撞模型与 VelStand 训练时一致，不等于整机表现改善；`ship_verdict=NOT_SHIPPABLE` 不变。
- **板子离线**：本轮全程离线本机验证，未上板；电池上次记录 6.85V / 15%，站立实测前仍需充电。
- **训练本体未重跑**：本次不触发重训（AGENTS.md 规则：改训练侧代码才必须重训；这里改的是本机校零/对照用的 venv 包内 MJCF，不是训练配置，也未改任何奖励/编舞）。若将来要据此重新训练或导出策略，再按规则走。
- **网络二手资料的可靠性**：仅作背景，五派分工中的"allcollisions 无任务使用"已被一手源码推翻，不采信。

## 8. 相关文件

- 作业单：`docs/active/microduck-站立与迈步实测作业单-2026-12-01.md`（已同步本次结论）
- 切换文档：`docs/active/microduck-主程序切换fanhao-control48-2026-12-01.md`
- 验证脚本：`E:/tmp/verify_include_swap.py`、`E:/tmp/verify_mjcf_collision.py`
- 一手来源：`.upstream/microduck_rl-develop/src/mjlab_microduck/tasks/__init__.py`、`.upstream/replica/docs/upstream-status.json`、`.upstream/replica/docs/actuator-selection.en.md`
