# MicroDuck 感知环 v3 常驻化 + robotctl v60 对齐（2026-12-22 22:0x）

用户指令：「把4、5做了」——对应上一轮板上可做清单第 4 项（感知环 v3 常驻化）与第 5 项（robotctl v37 警告）。
两项均落地并有板上验证；零 intent、零关节物理、物理态 held → held 不变。

## 1. 第 5 项：robotctl v60 编译上板，消除 v37 警告

### 1.1 一手根因
- 板上 `/usr/local/bin/robotctl → /opt/robot/daemon/current/bin/robotctl`，属 release `0.15.1-dev.local.1791003732.g1fa8438`，内置 `API_VERSION=37`。
- 板上 robotd 已是 v60 backport 固件 `92b813cb`；每次调用 robotctl 都告警：`robotd speaks API v60 and this robotctl speaks v37`。
- `/opt/robot/daemon/releases/` 只有一个 release，无更高版本可升 ⇒ 从我们自己的 v60 workspace 交叉编译同协议 CLI 对齐。

### 1.2 源码增量（照官方 v60，不掺私货）
workspace `.workbuddy/evidence/b-v60-mouth-family-20261222/robotctl/src/main.rs` 补 4 处（先备份 `main.rs.bak-before-v60-cli-20261222`）：
1. `hello_result()` 的 `HelloParams` 补 `client: None`（v60 backport 加字段后原构造点缺字段，编译报错 E0063；官方 `pollen-main/robotctl/src/main.rs:2088-2090` 同值）。
2. `Namespace` 加 `Autonomous { state: Option<String> }`（`value_parser = ["on","off"]`）。
3. `run()` 加 `Namespace::Autonomous { state } => return run_autonomous(&cli.robot_socket, state.as_deref())`。
4. 新增 `run_autonomous()`，逐行对齐官方 `pollen-main/robotctl/src/main.rs:1130-1155`：发 `Call::RobotAutonomous(AutonomyParams { active })` 再读 `Call::RobotMode` 输出 `mode.autonomous`。

### 1.3 编译与上板护栏
- WSL `MicroDuckUbuntu` + `CARGO_ZIGBUILD_ZIG_PATH=/root/.local/bin/zig`，`cargo zigbuild --release --target aarch64-unknown-linux-gnu.2.31 -p robotctl` → BUILD_RC=0，`4501744B`，sha `640c0216808135919f289074e3a905adc87cdaef314f66439c204b771982aafa`。
- 上传 `/tmp/robotctl-v60` 校验 sha 一致；备份板上原件 `/opt/robot/daemon/current/bin/robotctl.before-v60-20261222`（sha `8594234e8b85d04766c88711d8a2f22ea437c4a282c10c141caac861ad20a4a4`）；`install` + `mv -f` 原子替换。
- 回读验证：磁盘 sha = `640c0216...`；`policy list` 无 v37 告警、槽位全正常；`robotctl autonomous` 输出 `the duck on its own is off`（`autonomous=false` 只读查询，未打开开关）。

## 2. 第 4 项：感知环 v3 常驻化

### 2.1 设计（不重写采集逻辑）
- `.workbuddy/evidence/_ssh_helper/md_perception_ring_daemon.py`：直接 `import md_perception_ring_v3 as ring` 复用已验证的 `ring.run()`，只加循环与状态落盘。
- 单实例 `flock` 锁 `/tmp/md-perception-ring/daemon.lock`；每轮状态原子写 `/tmp/md-perception-ring/state.json`（`.tmp` → `os.replace`）。
- 零 intent、零 robotd 写、零关节物理；`--quack-on-avoid` 默认关闭，不制造声音；麦克风 `--mic` 走 dsnoop 第二路，与 robotd pet-detect 那路共存。
- 运行时状态目录放 `/tmp`（非 `/run`）：`/run` 属 root，避免引入额外 root 依赖；支持 `MD_RING_STATE_DIR` 覆盖。

### 2.2 systemd 服务（可按开关启停）
`/etc/systemd/system/md-perception-ring.service`：
- `After=robotd.service mediad.service tofd.service`、`Wants=mediad.service tofd.service`
- `User=radxa`、`ExecStart=/usr/bin/python3 -u /usr/local/lib/md-perception-ring/md_perception_ring_daemon.py --interval 5 --mic --mic-ms 1500`
- `Restart=on-failure`、`RestartSec=2`、`systemctl enable --now` 已启用。

### 2.3 板上验证
- 服务 active（PID 135171 → 重启后 136558），`enabled`；`systemctl stop` → inactive、`systemctl start` → active，开关闭环通过。
- 稳定轮次 `round=5/6/7`：`ok=True cam=1/1 imu=2/2 tof=5/5 mic=ON errors=[]`。
- 麦克风共存：`robotd` 的 `arecord -D md_mic_shared` PID 102713 全程存活。
- 零物理影响：`robot.busStatus` → `policy_enabled=False homed=False mode=motion`（与常驻前一致）。

### 2.4 摄像头冷启动特性（已解释，非 bug）
- 首几轮 `camera: no frame arrived within the capture timeout`，`v4l2-ctl -d /dev/video0 --set-fmt-video=width=1280,height=720,pixelformat=UYVY --stream-mmap --stream-count=1` 直接抓到 1843200B（1280×720×2）⇒ 硬件与驱动正常。
- 根因在 mediad 按需供流（`capture.rs` 2s `wait_timeout_while`、`input-selector` 在 seed 与 camera 之间切换）：单次 `media.frame` 请求易撞冷启动超时，持续 demand 后 pipeline 稳定出帧（round 5–7 全绿，stop/start 后 round 1 再次冷启动超时，随后自行恢复）。
- daemon 对此已容错：单轮失败只记 `errors` 并继续下一轮，不退出、不伪绿。

## 3. 新登记错误与边界
- **错误 76**：①`/run` 下建运行时目录需 root，非 root 守护进程状态目录用 `/tmp`；②`systemctl is-active` 之外，查板载服务须先 `list-units --all`，且与 socket 路径不一一对应（错误 75）；③mediad `media.frame` 有按需供流冷启动超时，单次采样失败不能直接判"摄像头坏了"——用 `v4l2-ctl` 直抓排除硬件层，再用常驻/重试确认。
- **边界**：感知结果仍不进 65D 策略 obs（OBS_LEN=65），接策略需改 obs 并重训；`robotctl autonomous` 只做只读查询，autod 高阶行为仍需物理门开（上力扶正）后验；`ship_verdict=NOT_SHIPPABLE` 不变；训练未碰。
