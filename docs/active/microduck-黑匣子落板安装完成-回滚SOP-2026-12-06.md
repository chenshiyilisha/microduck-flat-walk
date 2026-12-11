# 黑匣子落板安装完成 + 回滚 SOP（2026-12-06，用户明确授权的唯一一次系统服务写板）

## 授权与边界

用户在澄清问题中明确选「**授权安装黑匣子**」（此前一直默认 `can_write=false`、需人拍板）。
本次是**用户单次授权**，不是通用能力：装完即固化验收判定器，判定器 `can_write` 恒 false、
永不自动装到其他板。全程：

- 零 intent、零扭矩、未碰 `0x0B`/HOME/寄存器、未改 robotd 服务本体与配置
- 只装两个**只读**服务：`duck-rec`（`robot.subscribe` 只读订阅）、`duck-journal`（`journalctl -f` 只读抄写）
- 黑匣子自录证据：`move.applied=[0,0,0]`、`limited_by=["deadman"]` —— 证实没有发出任何运动指令

## 装机前置（全部一手只读确认）

- 当前 `healthy=true`、8.09V、50Hz、`startup_failures=0`（`blackbox-install-preflight-20261206.json`）
- `robot.subscribe` PRESENT（非法参数回 `-32602 expected hz`；假方法 ABSENT 对照）
- radxa(uid=1000) 已在 `robot` 组(989)，`runuser -u radxa -- test -r /run/robotd.sock` rc=0
- radxa 的 PATH 有 `/usr/local/bin/robotctl` 与 `/usr/bin/python3`
- 板上无 duck 用户、无 `/home/duck`、两个 unit not-found ⇒ 需适配

## 实际改动（幂等 + 可回滚）

源文件逐字来自 `microduck-software/.upstream/replica/tools/radxa/onboard-analysis/`，sha256：

| 文件 | sha256 |
|---|---|
| duck_rec.py | 6a5c70f2…6133ef6 |
| duck_journal.py | f4f07375…780a84c |
| duck_health_log.py | c1798f45…5bd9768 |
| duck-rec.service | bba26b2c…5b875eded |
| duck-journal.service | 54b35800…1dfb753 |

改动内容：
1. 建目录 `/home/radxa/tools`、`/home/radxa/r17/rec`（radxa:radxa 0755）
2. 3 个 py 逐字放 `/home/radxa/tools/`（内容零改动，0644 radxa:radxa）
3. 2 个 unit 放到 `/etc/systemd/system/`，仅做三处适配：
   - `User=duck` → `User=radxa`
   - `/home/duck` → `/home/radxa`
   - 产品名 `Microduck` 与脚本名 `duck_*.py` 合法保留（必须与已装 py 同名）
   - 守卫：适配后仍含 `User=duck`/`/home/duck`/`duck@`/`--user=duck` 则拒绝安装
4. 写回滚脚本 `/home/radxa/rollback-blackbox.sh`（0755）
5. `systemctl daemon-reload` + `enable --now duck-rec.service duck-journal.service`

安装结果（`blackbox-install-result-20261206.json`）：`BLACKBOX_ENABLED`，两服务
`inactive → active`，创建开机自启 symlink。重跑安装脚本返回 `ALREADY_ACTIVE`，未重复写/重启（幂等已验）。

## 验证（服务 active ≠ 工作，必须验数据）

`verdict=BLACKBOX_VERIFIED`（`blackbox-verify-20261206.json`）：

| 文件 | 实例 | 实测 |
|---|---|---|
| `run-*.jsonl` | run-20261206-201154-bb980b7.jsonl | **3010 行**有效 50Hz 状态，`has_joints=true`，`rec_error=0`，3.6MB |
| `health-*.csv` | health-20261206-201154-bb980b7.csv | 117 行，8.086V/温度/WiFi，header 正确 |
| `journal-*.log` | journal-20261206-201155-bb980b7.log | 3757 行，478KB |

`run` 末行原文证据：`"policy":"held","move":{"applied":[0.0,0.0,0.0],"limited_by":["deadman"],...}`
⇒ 黑匣子录到的是**安全门把指令钳零**的状态，零 intent 得到独立佐证。

## 回滚 SOP（板上现成脚本）

```bash
# 一键回滚（停用并删除两个 unit，保留录制数据）
sudo bash /home/radxa/rollback-blackbox.sh
# 预期输出 BLACKBOX_ROLLED_BACK
# 手工核验：
systemctl is-active duck-rec.service duck-journal.service   # 应为 inactive/not-found
ls -l /etc/systemd/system/duck-*.service                     # 应不存在
# 录制数据保留在 /home/radxa/r17/rec/，回滚脚本不删数据
```

回滚脚本内容：`disable --now` 两服务 → 删两个 unit → `daemon-reload`。不删 `/home/radxa/tools`
的 py 与 `/home/radxa/r17/rec` 的数据（避免误删证据）。

## 固化与验证

- 安装脚本 `md_blackbox_install_board.py` + payload `md_blackbox_payload.py`；
  上传用自包含版 `md_blackbox_install_selfcontained.py`（payload 内嵌，单文件上传）
- 前置 `md_blackbox_install_preflight.py`、验证 `md_blackbox_verify_board.py`
- 验收判定器 `md_blackbox_installed_judge.py`：selftest **11/11**（10 负对照），
  真证据 `BLACKBOX_FULLY_VERIFIED / zero_intent=true / n_pass=10 n_fail=0`
- CLI 白名单 26→27（`--run blackbox-installed`），证据校验 `PASS 192 FAIL 0`（30+27×6）
- 门禁 §4.54（selftest 11 + 真证据 10 = 21），4.40 段 216→222

## 已知但可接受

- `robotctl` v37 与 robotd API v43 版本不匹配告警，但 `robotctl health --json` 实测正常返回
  （health log 依赖的字段齐全），CSV 117 行电压/温度有真实值 ⇒ 不影响录制。
- 录制脚本 7200 秒（2h）后自行退出，unit `Restart=always` 会重开新的录制文件。

## 边界

物理门仍全关：未上扭矩、未发 intent、未碰 `0x0B`/HOME/寄存器。
`ship_verdict=NOT_SHIPPABLE` 不变。本次唯一写板＝用户明确授权的黑匣子日志服务。
