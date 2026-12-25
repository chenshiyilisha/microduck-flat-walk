# fanhao 刷板链防变砖网落地（2026-12-25 19:2x–19:4x）

> 触发：用户「继续」，承接 `docs/active/microduck-未闭合项查资料闭合路径-2026-12-25.md` 待办 H 项。
> 原则：官方文档 + 血缘源码 + 板端只读实测三方交叉；不解析 `robotd.toml`、不改在役 unit、不启用自动回滚、零物理动作。

## 1. 结论先给

**板上原有的官方 `robot-boot-check` / `robot-rescue` 对 fanhao 刷板链 100% 失效**，缺口已用本板专用网 `md_boot_recovery_net.py` 闭合：20/20 合成自检全绿、板端 timer 已 enabled、golden 已发布为 `4d318e58`、`auto_rollback=false` 默认只告警不自动替换。

## 2. 缺口的一手证据

| 来源 | 事实 |
|---|---|
| 板端只读 `systemctl show robotd -p ExecStart --value` | `{ path=/opt/robot/fanhao/robotd ; argv[]=/opt/robot/fanhao/robotd --socket /run/robotd.sock --params /etc/robot/feetech-ft5/robotd.toml --port /dev/ttyS2 }` |
| 板端 `/usr/local/sbin/robot-rescue`（sha `b78473d7…`）`scripts/robot-rescue:101-103,184-203` | 只把 `/opt/robot/daemon/current` 原子切到 `golden`；不触碰 `/opt/robot/fanhao/robotd` |
| 板端 `updaterd.service` | `inactive dead`，本板未启用 updater 体系 |
| 板端 `/usr/local/sbin/robot-boot-check`（sha `1ac92f6c…`） | 旧版：`OnBootSec` 三分钟单次判定，成员 `updaterd/robotd/configd/btd` |
| 血缘 `docs/design/boot-recovery-net.md:10-33,53-93,140-165,167-203` | `OnFailure=` 不适合 `Restart=always` 的 crash-looper；须 watch + 正证据谓词 + golden + breadcrumb 循环保护 + 原子 rename |

结论：刷坏 `/opt/robot/fanhao/robotd` 时，`robotd` 无限重启但永不进入 `failed`，官方恢复网既看不到也切不动，全靠人工从 17 份备份里挑一个恢复。

## 3. 成员准入（遵循官方「硬件缺失时等待而不退出」规则）

板端实测属性：

| unit | ExecStart | Restart | 入集 | 理由 |
|---|---|---|---|---|
| `robotd.service` | `/opt/robot/fanhao/robotd` | always | ✅ | 等电机总线，等待而非退出；刷板直接受害者 |
| `configd.service` | `/opt/robot/daemon/current/bin/configd` | always | ✅ | 提供 `system.pin`，`btd` 手机配对依赖它 |
| `btd.service` | `/opt/robot/daemon/current/bin/btd` | always | ✅ | 无网络时 BLE 是唯一入口 |
| `padd.service` | `/opt/robot/feetech-ft5-r5/startup_gate.py` | always | ❌ | 缺 robotd socket 时按设计干净退出（官方明确排除） |
| `updaterd.service` | `/opt/robot/daemon/current/bin/updaterd` | on-failure | ❌ | 本板 inactive dead，不在恢复路径 |
| `tofd`/`mediad` | 各自二进制 | always | ❌ | 硬件/相机缺失时退出语义未逐项核实，按准入规则不纳入，避免硬件故障误回滚 |

## 4. 落地内容

新增 `.workbuddy/evidence/_ssh_helper/md_boot_recovery_net.py`（已登记 toolbox `fanhao-boot-recovery-net`），生成并部署：

- `/usr/local/sbin/md-boot-check`：watch 而非 `OnFailure=`；每 2 s 轮询，全成员 `active` 连续 10 s 判起；`failed` 或 `NRestarts>=3` 判未起；deadline 60 s（clamp 20–300）；uptime >600 s 拒绝；`--dry-run` 退出 3 表示会接管。
- `/usr/local/sbin/md-boot-rescue`：只读 golden symlink 与 breadcrumb，不解析任何配置；循环保护（已有 `rescued` 拒动，`--force` 人工绕过）、`already golden` 拒动、无 golden 拒动；cp 到临时文件后 `mv -fT` 原子覆盖 `/opt/robot/fanhao/robotd`；`--reboot` 默认关，由 boot-check 传入。
- `md-boot-check.service`：`Conflicts=shutdown.target`、**无 `[Install]` 段**（防止 `enable --now` 在刷板中途触发回滚）。
- `md-boot-check.timer`：`OnBootSec=1s`，已 enabled。
- `/etc/robot/md-boot-recovery.conf`：`auto_rollback=false`（默认只把失败写 journal 并打印人工命令）。
- 刷板链接入：`md_control69_flash.py::do_restart` 在 `rc==0` 且 `exe_sha==EXPECTED_SHA` 后调用 `board_clear_breadcrumb()`（对应官方 `Engine::record_rescue` 语义），一次经验证的刷板才打开循环保护。

## 5. 验证（板端 + 合成）

| 项 | 结果 |
|---|---|
| `md_boot_recovery_net.py --selftest` | **20/20 ALL_PASS**（正常起、crashloop、failed、人工停止不误触发、uptime guard、auto_rollback 关/开、breadcrumb 循环保护、already golden、清 breadcrumb 重开、无 golden、reboot 开关、members/unit 断言） |
| `md_control69_flash.py --selftest` | **24/24 ALL_PASS**（接入后无回归） |
| `--apply` | `INSTALLED` / timer `enabled` / `auto_rollback=false` |
| `--publish-golden --sha 4d318e58` | `robotd.bak-control69-20261225-170742`（sha `4d318e58f69c…`，MOUNT rank3 10/10 已验证，且 ≠ 当前 live `35dea892`） |
| 板端 `md-boot-check --dry-run` | `RC=2`，stderr `up for 3357s, past boot deadline; not a boot check`（uptime guard 真机生效） |
| 板端 `md-boot-rescue --dry-run` | `RC=0`，`would swap … from 35dea892… to golden … (4d318e58…)`，零写入 |
| 副作用守卫 | `LIVE_SHA=35dea892…`、`NRestarts=0`、`BREADCRUMB=ABSENT`；`robotd` 未重启、未替换 |

## 6. 边界与后续

- `auto_rollback=false`：**故意不启用自动替换**；本轮只建立好恢复能力与 golden，真机崩溃循环注入（官方 `docs/design/boot-recovery-net.md:244-262` 亦注明其未在真实 systemd 上验证）留待板稳定后单独做。
- 官方旧版 `robot-boot-check`（三分钟单次）仍在，但其成员 `updaterd` 为 `inactive`、无 `NRestarts>=3`/`failed`，不会误触发；本工具是独立层，不覆盖官方文件。
- 本轮错误 149（当前在役 `35dea892` 漏独立备份，golden 须选与 live 不同的已验证 sha）、错误 150（合成 stub `export PROPS={...}` 未加单引号致静默假阴性，自检必须断言副作用）已入复盘。
- 不变：`autonomous=false`、零物理行走 intent、板电压仍降（19:34 为 7.563 V，未做物理试探）、`ship_verdict=NOT_SHIPPABLE`。
