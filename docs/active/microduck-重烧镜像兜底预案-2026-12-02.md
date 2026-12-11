# 重烧镜像兜底预案（2026-12-02 预备，当前未执行）

_回应「如果不行的话就重新烧录镜像，这个也提前做好准备」。全部为离线准备：镜像已核实、脚本已定位、判据已写清。**当前没有重烧、没有拔卡、没有改镜像**。_

## 0. 一句话结论（先看这个，能省一整晚）

**重烧 R1 镜像不能解决零位问题，反而会把 kissqy 样机标定原样带回来。** fanhao 一手 `踩坑记录.md:183-186` 写得明明白白：镜像是从他样机做出来的，`hd1910-calibration.toml` 里零位是他那只鸭的（2281、2176……）、方向全 −1、`imu_mount_verified=true`，只有 `motion_enabled=false` 挡着。我们今晚查到的板上 zero_raw 正是这组值。

所以：**重烧 = 回到已知干净状态，不是终点**。重烧后第一件事仍然是 `microduck-重校零位上板执行单-2026-12-02.md` 的 0x0B 逐颗重校。若把重烧当解法，会原地转回昨晚。

---

## 1. 什么情况下才真的重烧（决策判据）

| 触发条件 | 判据 | 动作 |
|---|---|---|
| 0x0B 写不进 EEPROM | `--apply` 后回读 `offset` 寄存器 31 不变、pos 仍非 2048，且确认 reg55 未锁 / stty 串口正常 | 先试回滚 + 单颗重试；连续 2 颗失败才考虑重烧 |
| 舵机总线大面积失联 | 负对照之外的 15 颗中 >5 颗 ping 无应答 | 先查供电/线序，再考虑重烧 |
| robotd 起不来 / 标定文件损坏 | `healthy=false` 且恢复备份后仍失败 | 重烧 |
| 软件侧反复回滚无效 | 备份恢复后仍无法进入干净状态 | 重烧 |

**不该触发重烧**：关节偏差大、IMU 读数异常、`enable` 被拒——这些是标定/配准问题，重烧后照样存在，按执行单重校即可。

---

## 2. 镜像资产（2026-12-02 离线实算，可直接用）

| 项 | 值 | 状态 |
|---|---|---|
| 镜像 | `microduck-software/.upstream/downloads/microduck-zero3w-0.15.1-R1-V112.img` | 3.0 GB，**未压缩 raw img，不要再解压 xz** |
| 实算 sha256 | `d8207edea3a3abf8234cb16cf18c859c94292ca492e5f2eff3a981e2fbd24f41` | ✅ 与 11-14 操作卡记录**逐字一致**（本轮 `sha256sum` 实算） |
| 构建脚本 | `microduck-software/.upstream/replica/tools/radxa/kissqy-r1-v112.sh` | 已定位 |
| 验证脚本 | `microduck-software/.upstream/downloads/verify_v112.sh` | 已定位 |
| 契约 | `microduck-software/tools/hd1910/card_build_contract.json` | 已定位 |
| 依赖 deb | 南阳理工镜像站的 `u-boot-rk2410_2017.09-64-39cd993_arm64.deb` | 11-14 已缓存，sha256 `fb319203…bce7` 与脚本 pin 一致；**构建时零联网** |
| 原包 | R1 原始镜像（未换引导） | 本机仍有；若 V1.12 引导不适用可退回 |

## 3. 重烧前必须备份的东西（拔卡前，SSH 只读抓）

```bash
# 口令走 stdin；以下均只读抓取，落到本机
cd E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/scripts/microduck-stand-walk
printf '%s\n' '<口令>' | python md_preflight_rezero.py   # 已会抓标定副本到 E:\tmp
```

另外手工抓（只在决定重烧时做）：

| 源 | 目的 | 为什么 |
|---|---|---|
| `/etc/robot/feetech-ft5/hd1910-calibration.toml` | 本地 `E:\tmp`（预检已抓） | 回滚 + 证据 |
| `/etc/robot/feetech-ft5/robotd.toml` | 本地 | 我们加过的 `[trunk_imu]` 段 |
| `/home/duck/r17/` 日志、录像 | 本地 | 现场证据；重烧即丢 |
| `/opt/robot/` 下自训练模型 / 策略（若有） | 本地 | 重烧即丢 |
| `/tmp/md-rezero-backup-*.json`（若已跑过） | 本地 | 舵机 offset 原值 |

⚠️ 凭据文件 `.workbuddy/credentials.local.md` 是本机文件，不受重烧影响，但**不要**把它复制到卡上或任何交付物里。

## 4. 重烧步骤（沿用 11-14 已验证的操作卡，不重复展开）

详细步骤见 `docs/active/microduck-主板到货-烧卡操作卡-2026-11-14.md` §3–§5。要点：

1. 卡插回 PC，确认目标是 **USB / 62.3 GB / 非系统盘**（负对照：不得命中两块 NVMe）。
2. Rufus（本机 `rufus-4.15p.exe`，sha256 `84c8a437…be106`，签名 Valid）或上游推荐的 balenaEtcher，选 `V112.img`，**必须 DD Image mode**。
3. 写完后 Windows 弹「需要格式化」一律**取消**；安全弹出，插回主板。
4. 完整断电重启；用 `verify_v112.sh` 复核扇区 64 / 16384 md5。
5. 判活顺序：`robotctl health` → SSH banner → 15 颗舵机应答 → IMU ready。

## 5. 重烧之后第一件事（不能跳过）

1. **马上换掉样机标定**：按 `microduck-重校零位上板执行单-2026-12-02.md` 走摆站姿 → 0x0B 重校 → 写本机 zero/dir/HOME。一手 §5 第 6 条原文：「刷完先按上一条换成自己的零位和方向，IMU 安装方向重新确认，再碰 HOME 和运动开关。」
2. **IMU 不能继承样机的 `imu_mount_verified=true`**：重新确认；我们 21:27 算出的本机配准四元数可作为起点，但现场必须复核。
3. 恢复我们改过的 `robotd.toml` `[trunk_imu]` 段（若重烧覆盖）。
4. 再跑五项判据；没绿之前 `ship_verdict=NOT_SHIPPABLE` 不变。

## 6. 诚实标注的未验证点

- **板子丝印版本仍未确认**：换引导是 V1.12（AIC8800）专属；若背面是 V1.12J 或其他，先用未换引导的 R1 原包。标 `UNVERIFIED_hardware`。
- **Rufus DD 模式写卡后能否启动**：11-14 未实机验证，属对上游 Etcher 方案的替代；若 Etcher 便携版已下载完，优先用 Etcher。
- **本预案未执行**：镜像只做了 sha256 校验，未拔卡、未写入、未启动验证。

## 7. 与当前态的关系

- 当前 `ship_verdict=NOT_SHIPPABLE`、`live_hardware_accessed=false` 不变。
- 重烧预案是**兜底**，不是默认路径；默认路径仍是 0x0B 重校零位。
- 两条路最终都汇到同一件事：**这台机器必须有自己的零位标定**。
