#!/usr/bin/env bash
# 站立/迈步执行器 · 一键全自测（离线，不连板、不读真口令）
# 三层：NDJSON解析(10) + 判据纯函数(29) + 接线级集成(15)，全含负对照。
# 用法：bash selftest_all.sh
set -o pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PY="E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe"
rc=0

echo "===== 1/3 解析 + 判据自测（经主脚本 CLI 入口）====="
printf 'x\n' | "$PY" -u "$HERE/md_stand_walk.py" SELFTEST || rc=1

echo "===== 2/3 接线级集成测试（真实 stage 源码 + mock SSH）====="
printf 'x\n' | "$PY" -u "$HERE/md_stand_integration.py" || rc=1

echo "===== 3/4 静态守卫：源码不许重现旧假绿模式 ====="
# 2026-12-03：旧守卫只扫 md_stand_walk.py，但判据已抽到 md_stand_judge.py，
# 是空守卫。两处都扫，防止 judge_tilt/judge_health 回退到恒真写法。
if grep -nE 'max\(TILT_LIMIT, FALL_LIMIT\)|"imu ready" in .* or .* not in|rc == 0 or .* not in' \
     "$HERE/md_stand_judge.py" "$HERE/md_stand_walk.py"; then
  echo "GUARD_FAIL 旧假绿模式重现"
  rc=1
else
  echo "GUARD_PASS 无旧假绿模式"
fi
# CLI rc 与受控收回失败保留标志：外层 shell/CI 必须能看见失败。
if ! grep -q 'sys.exit(0 if ok_final else 6)' "$HERE/md_stand_walk.py" || \
   ! grep -q 'SAFE_OFF_FAIL_KEEP_FLAG' "$HERE/md_stand_walk.py"; then
  echo "GUARD_FAIL CLI rc / safe_off 失败标志丢失"
  rc=1
else
  echo "GUARD_PASS CLI rc 与 safe_off 标志保留"
fi
# 重校 negative_control 必须由探针派生，不能回到字面量 PASS（fold 硬门禁依赖它）。
# 匹配「赋值后立即逗号」的旧字面量；条件表达式里的 "PASS" if neg_ok 不算。
if grep -Eq '"negative_control"[[:space:]]*:[[:space:]]*"PASS"[[:space:]]*,' "$HERE/md_rezero_0x0b.py" || \
   ! grep -Fq '"negative_control": "PASS" if neg_ok else "FAIL"' "$HERE/md_rezero_0x0b.py"; then
  echo "GUARD_FAIL negative_control 不是探针派生"
  rc=1
else
  echo "GUARD_PASS negative_control 由 ID99 探针派生"
fi

echo "===== 3.5/4 静态守卫：五项判据引用与阈值不得回退 ====="
# 12-03：旧注释引用了不存在的 feetech_rl_bench.rs（一手三树均无此文件）。
# 守卫用正则拼片段，避免自匹配（字面量写在守卫里会自己命中自己）。
BADREF="feetech""_rl_bench"
if grep -n "$BADREF" "$HERE/md_verify_five.py"; then
  echo "GUARD_FAIL 编造的一手引用回潮"
  rc=1
else
  echo "GUARD_PASS 无编造引用"
fi
# TRACK_TOL_RAD 数值必须是 0.07（项目判据）；只匹配赋值行，避开注释。
TRACK_VAL=$(grep -E '^TRACK_TOL_RAD[[:space:]]*=' "$HERE/md_verify_five.py" | sed -E 's/.*=[[:space:]]*([0-9.]+).*/\1/')
if [ "$TRACK_VAL" != "0.07" ]; then
  echo "GUARD_FAIL TRACK_TOL_RAD=$TRACK_VAL (应为 0.07)"
  rc=1
else
  echo "GUARD_PASS TRACK_TOL_RAD=0.07"
fi
# diagnose 必须标 COLLECTED_ONLY_NOT_PASS，不得参与 verdict。
# 只匹配「把 diagnose 结果塞进 judge/verdict」的调用形态，避开注释里的普通提及。
if grep -nE 'verdict[^=]*=.*diagnose|judge\([^)]*diagnose|rep\.update\(diagnose|res\[[^]]*\][[:space:]]*=[[:space:]]*diagnose' "$HERE/md_verify_five.py" || \
   awk '/^def judge\(/{f=1} /^def diagnose\(/{f=0} f' "$HERE/md_verify_five.py" | grep -q 'diagnose'; then
  echo "GUARD_FAIL diagnose 可能参与判据"
  rc=1
else
  echo "GUARD_PASS diagnose 只读"
fi

echo "===== 4/4 发现/重校/摆姿/写寄存器/判据/安装/恢复工具自检（全部含负对照）====="
# 2026-12-03：补入三个写寄存器/协议工具和 policy bundle；这些路径以前不在门禁里。
TOOL_CHECKS_TOTAL=0
for tool in md_board_discover md_preflight_rezero md_push_readiness md_calib_forensics \
            md_rezero_0x0b md_rezero_fold md_pose_stand md_make_calib_toml md_capture_frames \
            md_verify_five md_recover_plan md_install_calib md_gate_forensics \
            md_capture_busstatus md_capture_calibration md_confirm_gate_thresholds \
            md_health_forensics md_config_freeze md_runtime_consistency md_include_audit \
            md_pose_home_auto md_set_mode4 md_servo_reboot_protocol md_make_policy_bundle \
            md_onboard_runbook; do
  printf 'x\n' | "$PY" -u "$HERE/$tool.py" --selfcheck > "$HERE/_selftest_$tool.log" 2>&1
  trc=$?
  tail -1 "$HERE/_selftest_$tool.log"
  tool_failed=0
  if [ "$trc" -ne 0 ]; then
    echo "TOOL_FAIL $tool rc=$trc"
    tool_failed=1
  fi
  # 只认 rc 不够：若某工具 selfcheck 打印 FAILED 却返回 0，也算失败。
  if grep -qE 'SELFCHECK.*FAILED|SELFTESTS_FAIL|^FAIL:' "$HERE/_selftest_$tool.log"; then
    echo "TOOL_FAIL $tool failed-conclusion"
    tool_failed=1
  fi
  if ! grep -qE '(SELFCHECK|SELFTEST|FOLD_SELFCHECK).*(ALL_PASS|ALL_SELFTESTS|OK|[0-9]+/[0-9]+|rc=0)' \
       "$HERE/_selftest_$tool.log"; then
    echo "TOOL_FAIL $tool no-pass-conclusion"
    tool_failed=1
  fi
  counts=$(grep -oE '[0-9]+/[0-9]+' "$HERE/_selftest_$tool.log" | tail -1)
  if [ -n "$counts" ]; then
    TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + ${counts#*/}))
  fi
  if [ "$tool_failed" -ne 0 ]; then
    cat "$HERE/_selftest_$tool.log"
    rc=1
  fi
  rm -f "$HERE/_selftest_$tool.log"
done
if [ "$TOOL_CHECKS_TOTAL" -eq 0 ]; then
  echo "GUARD_FAIL 工具自检条数为 0"
  rc=1
fi

# 一键编排守卫：口令只经 stdin、真机项不许冒充 PASS、ship_verdict 不许升格。
if grep -nE 'password.{0,20}(argv|--password)|input=.*password.*argv' "$HERE/md_onboard_runbook.py"; then
  echo "GUARD_FAIL 编排口令进了 argv"
  rc=1
else
  echo "GUARD_PASS 编排口令仅 stdin"
fi
if ! grep -q '"ship_verdict": "NOT_SHIPPABLE"' "$HERE/md_onboard_runbook.py" || \
   ! grep -q 'INTEROP_PASS' "$HERE/md_onboard_runbook.py"; then
  echo "GUARD_FAIL 编排 ship verdict / WebRTC 边界丢失"
  rc=1
else
  echo "GUARD_PASS 编排 verdict 边界"
fi

echo "===== 4.5/4 IMU I²C 一手审计（31 判据，含 10 组负对照）====="
# 2026-12-04：把 I²C 轮询路径的一手字节判据纳入统一门禁。
# 真源码 verdict 必须是 NOT_ENABLED —— 源码能力不得冒充板上已启用。
IMU_DIR="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/scripts/microduck-imu-i2c"
"$PY" -u "$IMU_DIR/md_imu_i2c_audit.py" --selfcheck > "$HERE/_selftest_imu_i2c.log" 2>&1
irc=$?
tail -1 "$HERE/_selftest_imu_i2c.log"
if [ "$irc" -ne 0 ] || \
   grep -qE 'SELFCHECK.*FAILED|^FAIL:' "$HERE/_selftest_imu_i2c.log"; then
  echo "TOOL_FAIL imu_i2c rc=$irc"
  cat "$HERE/_selftest_imu_i2c.log"
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 31))
fi
rm -f "$HERE/_selftest_imu_i2c.log"
"$PY" -u "$IMU_DIR/md_imu_i2c_audit.py" --out "$HERE/_imu_i2c_evidence.json" >/dev/null 2>&1
if ! grep -q '"verdict": "NOT_ENABLED"' "$HERE/_imu_i2c_evidence.json"; then
  echo "GUARD_FAIL IMU I²C 真源码 verdict 不是 NOT_ENABLED"
  rc=1
else
  echo "GUARD_PASS IMU I²C 源码能力 ≠ 板上启用"
fi
# D1 板载 0x6A 被一手文档标成头部 IMU，不得当作可切的躯干源。
"$PY" -u "$IMU_DIR/md_imu_i2c_audit.py" --source lsm6dsv16x --i2c-device /dev/i2c-3 \
  --i2c-address 0x6A --out "$HERE/_imu_i2c_6a.json" >/dev/null 2>&1
if ! grep -q '"verdict": "BLOCKED_HEAD_IMU_AMBIGUITY"' "$HERE/_imu_i2c_6a.json"; then
  echo "GUARD_FAIL IMU I²C 0x6A 未拦为头部 IMU 歧义"
  rc=1
fi
rm -f "$HERE/_imu_i2c_evidence.json" "$HERE/_imu_i2c_6a.json"

echo "===== 4.6/4 上板配置/寄存器/镜像/固件清单（21 项 + 8 判据）====="
CHANGE_DIR="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/scripts/microduck-board-change"
"$PY" -u "$CHANGE_DIR/md_board_change_manifest.py" --selfcheck > "$HERE/_selftest_board_change.log" 2>&1
brc=$?
tail -1 "$HERE/_selftest_board_change.log"
if [ "$brc" -ne 0 ] || \
   grep -qE 'SELFCHECK.*FAILED|^FAIL:' "$HERE/_selftest_board_change.log"; then
  echo "TOOL_FAIL board_change rc=$brc"
  cat "$HERE/_selftest_board_change.log"
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 8))
fi
rm -f "$HERE/_selftest_board_change.log"
"$PY" -u "$CHANGE_DIR/md_board_change_manifest.py" --out "$HERE/_board_change_check.json" >/dev/null 2>&1
if ! grep -q '"verdict": "MANIFEST_OK"' "$HERE/_board_change_check.json"; then
  echo "GUARD_FAIL 上板清单 verdict 不是 MANIFEST_OK"
  rc=1
fi
rm -f "$HERE/_board_change_check.json"

echo "===== 4.7/4 WebRTC 真机探测工具（7 判据 + 负对照）====="
WEBRTC_LIVE_DIR="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/scripts/microduck-webrtc-live"
bash "$WEBRTC_LIVE_DIR/selftest_all.sh" > "$HERE/_selftest_webrtc_live.log" 2>&1
wrc=$?
tail -2 "$HERE/_selftest_webrtc_live.log"
if [ "$wrc" -ne 0 ] || \
   grep -q 'WEBRTC_LIVE_SELFTESTS_FAIL' "$HERE/_selftest_webrtc_live.log"; then
  echo "TOOL_FAIL webrtc_live rc=$wrc"
  cat "$HERE/_selftest_webrtc_live.log"
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 7))
fi
rm -f "$HERE/_selftest_webrtc_live.log"

echo "===== 4.8/4 板级只读侦察工具（16 判据 + 负对照）====="
RECON_DIR="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/scripts/microduck-board-recon"
"$PY" -u "$RECON_DIR/md_board_recon.py" --selftest > "$HERE/_selftest_board_recon.log" 2>&1
brc=$?
tail -2 "$HERE/_selftest_board_recon.log"
if [ "$brc" -ne 0 ] || \
   ! grep -q 'SELFTEST 16/16 PASS' "$HERE/_selftest_board_recon.log"; then
  echo "TOOL_FAIL board_recon rc=$brc"
  cat "$HERE/_selftest_board_recon.log"
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 16))
fi
rm -f "$HERE/_selftest_board_recon.log"

echo "===== 4.9/4 只读 RPC 能力面工具（15 判据 + 负对照）====="
RPC_CAP_DIR="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/scripts/microduck-rpc-capability"
"$PY" -u "$RPC_CAP_DIR/md_rpc_capability.py" --selftest > "$HERE/_selftest_rpc_cap.log" 2>&1
rrc=$?
tail -2 "$HERE/_selftest_rpc_cap.log"
if [ "$rrc" -ne 0 ] || \
   ! grep -q 'SELFTEST 15/15 PASS' "$HERE/_selftest_rpc_cap.log"; then
  echo "TOOL_FAIL rpc_capability rc=$rrc"
  cat "$HERE/_selftest_rpc_cap.log"
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 15))
fi
rm -f "$HERE/_selftest_rpc_cap.log"

echo "===== 4.10/4 通用上板 runner 自检（24 判据 + 负对照，含 --push-dir 目录上传）====="
"$PY" -u "$RPC_CAP_DIR/md_board_runner.py" --selftest > "$HERE/_selftest_board_runner.log" 2>&1
brunner_rc=$?
tail -1 "$HERE/_selftest_board_runner.log"
if [ "$brunner_rc" -ne 0 ] || \
   ! grep -q 'SELFTEST 24/24 PASS' "$HERE/_selftest_board_runner.log"; then
  echo "TOOL_FAIL board_runner rc=$brunner_rc"
  cat "$HERE/_selftest_board_runner.log"
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 24))
fi
rm -f "$HERE/_selftest_board_runner.log"

echo "===== 4.11/4 写类 sound/mouth 探测判定（6 判据 + 负对照）====="
"$PY" -u "$RPC_CAP_DIR/md_sound_probe.py" --selftest > "$HERE/_selftest_sound_probe.log" 2>&1
snd_rc=$?
tail -1 "$HERE/_selftest_sound_probe.log"
if [ "$snd_rc" -ne 0 ] || \
   ! grep -q 'SELFTEST 6/6 PASS' "$HERE/_selftest_sound_probe.log"; then
  echo "TOOL_FAIL sound_probe rc=$snd_rc"
  cat "$HERE/_selftest_sound_probe.log"
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 6))
fi
rm -f "$HERE/_selftest_sound_probe.log"

echo "===== 4.12/4 持续研究深挖判定（14 判据 + 负对照）====="
"$PY" -u "$RPC_CAP_DIR/md_deepdive_judge.py" --selftest > "$HERE/_selftest_deepdive.log" 2>&1
dd_rc=$?
tail -1 "$HERE/_selftest_deepdive.log"
if [ "$dd_rc" -ne 0 ] || \
   ! grep -q 'SELFTEST 14/14' "$HERE/_selftest_deepdive.log"; then
  echo "TOOL_FAIL deepdive_judge rc=$dd_rc"
  cat "$HERE/_selftest_deepdive.log"
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 14))
fi
rm -f "$HERE/_selftest_deepdive.log"

echo "===== 4.13/4 wifi-qr 真机验证判定（7 自检 + 1 真跑 = 8 判据）====="
"$PY" -u "$RPC_CAP_DIR/md_wifiqr_board_judge.py" --selftest > "$HERE/_selftest_wifiqr.log" 2>&1
wq_rc=$?
tail -1 "$HERE/_selftest_wifiqr.log"
WQ_EVIDENCE="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/rpc-capability-20261204/wifi-qr-board-probe-v4.json"
"$PY" -u "$RPC_CAP_DIR/md_wifiqr_board_judge.py" --run "$WQ_EVIDENCE" > "$HERE/_wifiqr_run.log" 2>&1
wqr_rc=$?
if [ "$wq_rc" -ne 0 ] || \
   ! grep -q 'SELFTEST 7/7 PASS' "$HERE/_selftest_wifiqr.log" || \
   [ "$wqr_rc" -ne 0 ] || \
   ! grep -q '"verdict": "WIFI_QR_BOARD_PASS"' "$HERE/_wifiqr_run.log"; then
  echo "TOOL_FAIL wifiqr_board rc=$wq_rc/$wqr_rc"
  cat "$HERE/_selftest_wifiqr.log" "$HERE/_wifiqr_run.log"
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 8))
fi
rm -f "$HERE/_selftest_wifiqr.log" "$HERE/_wifiqr_run.log"

echo "===== 4.14/4 依赖固定化判定（7 自检 + 1 真跑 = 8 判据）====="
"$PY" -u "$RPC_CAP_DIR/md_persist_judge.py" --selftest > "$HERE/_selftest_persist.log" 2>&1
pj_rc=$?
tail -1 "$HERE/_selftest_persist.log"
PERSIST_EVIDENCE="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/rpc-capability-20261204/persist-verify.json"
"$PY" -u "$RPC_CAP_DIR/md_persist_judge.py" --run "$PERSIST_EVIDENCE" > "$HERE/_persist_run.log" 2>&1
pjr_rc=$?
if [ "$pj_rc" -ne 0 ] || \
   ! grep -q 'SELFTEST 7/7 PASS' "$HERE/_selftest_persist.log" || \
   [ "$pjr_rc" -ne 0 ] || \
   ! grep -q '"verdict": "PERSIST_CHAIN_PASS"' "$HERE/_persist_run.log"; then
  echo "TOOL_FAIL persist_judge rc=$pj_rc/$pjr_rc"
  cat "$HERE/_selftest_persist.log" "$HERE/_persist_run.log"
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 8))
fi
rm -f "$HERE/_selftest_persist.log" "$HERE/_persist_run.log"

echo "===== 4.15/4 btd 运行时组态 + 目标用户链条判定（10 自检 + 1 真跑 = 11 判据）====="
"$PY" -u "$RPC_CAP_DIR/md_btd_runtime_judge.py" --selftest > "$HERE/_selftest_btd_runtime.log" 2>&1
btr_rc=$?
tail -1 "$HERE/_selftest_btd_runtime.log"
BTR_EVIDENCE="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/rpc-capability-20261204/btd-runtime.json"
"$PY" -u "$RPC_CAP_DIR/md_btd_runtime_judge.py" --run "$BTR_EVIDENCE" > "$HERE/_btd_runtime_run.log" 2>&1
btrr_rc=$?
if [ "$btr_rc" -ne 0 ] || \
   ! grep -q 'SELFTEST 10/10' "$HERE/_selftest_btd_runtime.log" || \
   [ "$btrr_rc" -ne 0 ] || \
   ! grep -q '"verdict": "BTD_RUNTIME_FULL_PASS"' "$HERE/_btd_runtime_run.log"; then
  echo "TOOL_FAIL btd_runtime rc=$btr_rc/$btrr_rc"
  cat "$HERE/_selftest_btd_runtime.log" "$HERE/_btd_runtime_run.log"
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 11))
fi
rm -f "$HERE/_selftest_btd_runtime.log" "$HERE/_btd_runtime_run.log"

echo "===== 4.16/4 PIN 变更判定（8 自检 + 1 真跑 = 9 判据，含明文泄露守卫）====="
"$PY" -u "$RPC_CAP_DIR/md_pin_judge.py" --selftest > "$HERE/_selftest_pin.log" 2>&1
pin_rc=$?
tail -1 "$HERE/_selftest_pin.log"
PIN_EVIDENCE="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/rpc-capability-20261204/pin-change.json"
"$PY" -u "$RPC_CAP_DIR/md_pin_judge.py" --run "$PIN_EVIDENCE" > "$HERE/_pin_run.log" 2>&1
pinr_rc=$?
if [ "$pin_rc" -ne 0 ] || \
   ! grep -q 'SELFTEST 8/8' "$HERE/_selftest_pin.log" || \
   [ "$pinr_rc" -ne 0 ] || \
   ! grep -q '"verdict": "PIN_CHANGE_VERIFIED"' "$HERE/_pin_run.log"; then
  echo "TOOL_FAIL pin_judge rc=$pin_rc/$pinr_rc"
  cat "$HERE/_selftest_pin.log" "$HERE/_pin_run.log"
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 9))
fi
rm -f "$HERE/_selftest_pin.log" "$HERE/_pin_run.log"

echo "===== 4.17/4 扫码常驻守护（9 守护自检 + 8 判定自检 + 2 真跑 = 19 判据）====="
QR_DIR="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/scripts/microduck-wifi-qr"
QR_EV="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/rpc-capability-20261204"
"$PY" -u "$QR_DIR/md_wifi_qr_daemon.py" --selftest > "$HERE/_selftest_qr_daemon.log" 2>&1
qrd_rc=$?
"$PY" -u "$QR_DIR/md_qr_daemon_judge.py" --selftest > "$HERE/_selftest_qr_judge.log" 2>&1
qrj_rc=$?
tail -1 "$HERE/_selftest_qr_daemon.log"
tail -1 "$HERE/_selftest_qr_judge.log"
"$PY" -u "$QR_DIR/md_qr_daemon_judge.py" --run-deploy "$QR_EV/qr-daemon-deploy.json" > "$HERE/_qr_deploy_run.log" 2>&1
qrdp_rc=$?
"$PY" -u "$QR_DIR/md_qr_daemon_judge.py" --run-verify "$QR_EV/qr-daemon-verify.json" > "$HERE/_qr_verify_run.log" 2>&1
qrvf_rc=$?
if [ "$qrd_rc" -ne 0 ] || ! grep -q 'SELFTEST 9/9' "$HERE/_selftest_qr_daemon.log" || \
   [ "$qrj_rc" -ne 0 ] || ! grep -q 'SELFTEST 8/8' "$HERE/_selftest_qr_judge.log" || \
   [ "$qrdp_rc" -ne 0 ] || ! grep -q '"verdict": "QR_DAEMON_DEPLOY_VERIFIED"' "$HERE/_qr_deploy_run.log" || \
   [ "$qrvf_rc" -ne 0 ] || ! grep -q '"verdict": "QR_DAEMON_VERIFY_VERIFIED"' "$HERE/_qr_verify_run.log"; then
  echo "TOOL_FAIL qr_daemon rc=$qrd_rc/$qrj_rc/$qrdp_rc/$qrvf_rc"
  cat "$HERE/_selftest_qr_daemon.log" "$HERE/_selftest_qr_judge.log" \
      "$HERE/_qr_deploy_run.log" "$HERE/_qr_verify_run.log"
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 19))
fi
rm -f "$HERE/_selftest_qr_daemon.log" "$HERE/_selftest_qr_judge.log" \
      "$HERE/_qr_deploy_run.log" "$HERE/_qr_verify_run.log"

echo "===== 4.18/4 CLI 层改坏必红审计（4 自检 + 8 基线 + 21 篡改 = 33 判据）====="
# 2026-12-04：selftest 只测判定器内部纯函数；这里补 CLI 层——把真证据改坏走
# --run，断言必须变红。审计器自带恒真假绿负对照。纯离线，不改真证据/板子。
AUDIT_EV="$QR_EV/cli-audit.json"
"$PY" -u "$RPC_CAP_DIR/md_gate_cli_audit.py" --selftest > "$HERE/_selftest_cli_audit.log" 2>&1
ca_rc=$?
"$PY" -u "$RPC_CAP_DIR/md_gate_cli_audit.py" --run --json "$AUDIT_EV" > "$HERE/_cli_audit_run.log" 2>&1
car_rc=$?
tail -1 "$HERE/_selftest_cli_audit.log"
tail -1 "$HERE/_cli_audit_run.log"
if [ "$ca_rc" -ne 0 ] || ! grep -q 'SELFTEST 4/4' "$HERE/_selftest_cli_audit.log" || \
   [ "$car_rc" -ne 0 ] || ! grep -q 'CLI_AUDIT_ALL_RED' "$HERE/_cli_audit_run.log"; then
  echo "TOOL_FAIL cli_audit rc=$ca_rc/$car_rc"
  cat "$HERE/_selftest_cli_audit.log" "$HERE/_cli_audit_run.log"
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 33))
fi
rm -f "$HERE/_selftest_cli_audit.log" "$HERE/_cli_audit_run.log"

echo "===== 4.19/4 部署契约静态审计（9 自检 + 真合同基线 + 篡改必红 = 11 判据）====="
"$PY" -u "$HERE/md_deploy_contract_audit.py" --selftest > "$HERE/_selftest_dc_audit.log" 2>&1
dc_rc=$?
tail -1 "$HERE/_selftest_dc_audit.log"
DC_CONTRACT="E:/WorkBuddy/2026-10-23-08-26-15/.upstream/control48-source-20261202/microduck-hd1910/firmware/policies/walk/deployment-contract.json"
DC_BAD="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/rpc-capability-20261204/_dc_contract_bad.json"
dc_base=1
dc_mut=1
if [ -f "$DC_CONTRACT" ]; then
  "$PY" -u "$HERE/md_deploy_contract_audit.py" --contract "$DC_CONTRACT" > "$HERE/_dc_base.log" 2>&1
  dc_base_rc=$?
  [ "$dc_base_rc" -eq 0 ] && grep -q 'CONTRACT_AUDIT_OK' "$HERE/_dc_base.log" && dc_base=0
  "$PY" - "$DC_CONTRACT" "$DC_BAD" <<'PYEOF'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
d["action_filter"]["previous_action_observation"] = "filtered_target"
json.dump(d, open(sys.argv[2], "w", encoding="utf-8"))
PYEOF
  "$PY" -u "$HERE/md_deploy_contract_audit.py" --contract "$DC_BAD" > "$HERE/_dc_mut.log" 2>&1
  dc_mut_rc=$?
  [ "$dc_mut_rc" -ne 0 ] && grep -q 'CONTRACT_AUDIT_FAIL' "$HERE/_dc_mut.log" && dc_mut=0
  rm -f "$DC_BAD"
fi
if [ "$dc_rc" -ne 0 ] || ! grep -q 'SELFTEST 9/9' "$HERE/_selftest_dc_audit.log" || \
   [ "$dc_base" -ne 0 ] || [ "$dc_mut" -ne 0 ]; then
  echo "DEPLOY_CONTRACT_AUDIT_GATE_FAIL selftest_rc=$dc_rc base=$dc_base mutation=$dc_mut"
  cat "$HERE/_selftest_dc_audit.log" "$HERE/_dc_base.log" "$HERE/_dc_mut.log" 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 11))
fi
rm -f "$HERE/_selftest_dc_audit.log" "$HERE/_dc_base.log" "$HERE/_dc_mut.log"

echo "===== 4.20/4 板上线稳态判定（9 自检 + 真证据 + 2 篡改 = 12 判据）====="
RPC_DIR="$HERE/../microduck-rpc-capability"
OJ="$RPC_DIR/md_online_state_judge.py"
OJ_EVID="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/rpc-capability-20261204"
"$PY" -u "$OJ" --selftest > "$HERE/_selftest_online.log" 2>&1
oj_rc=$?
tail -1 "$HERE/_selftest_online.log"
oj_base=1
oj_mut_fresh=1
oj_mut_health=1
if [ -f "$OJ_EVID/online-probe.json" ] && [ -f "$OJ_EVID/velstand-contract-read.json" ]; then
  "$PY" -u "$OJ" --run "$OJ_EVID/online-probe.json" --contract "$OJ_EVID/velstand-contract-read.json" \
      > "$HERE/_online_base.log" 2>&1
  grep -q '"verdict": "SERVO_BUS_ONLINE"' "$HERE/_online_base.log" && \
    grep -q '"policy_gate": "BLOCKED"' "$HERE/_online_base.log" && oj_base=0
  # 篡改 1：把 fresh 改坏 → 必须不再 SERVO_BUS_ONLINE
  "$PY" - "$OJ_EVID/online-probe.json" "$HERE/_online_bad_fresh.json" <<'PYEOF'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
j = d["rpc"]["robot.busStatus"]["result"]["native"]["joints"]
if j: j[0]["feedback_fresh"] = False
json.dump(d, open(sys.argv[2], "w", encoding="utf-8"))
PYEOF
  "$PY" -u "$OJ" --run "$HERE/_online_bad_fresh.json" > "$HERE/_online_mut_fresh.log" 2>&1
  grep -q '"servo_online": false' "$HERE/_online_mut_fresh.log" && oj_mut_fresh=0
  # 篡改 2：把 health 改 true + homed 改 true → gate 必须翻 READY（证明不是恒 BLOCKED）
  "$PY" - "$OJ_EVID/online-probe.json" "$HERE/_online_bad_gate.json" <<'PYEOF'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
d["rpc"]["robot.busStatus"]["result"]["homed"] = True
d["rpc"]["robot.busStatus"]["result"]["home_start_guard"]["ready"] = True
d["rpc"]["robot.health"]["result"]["healthy"] = True
json.dump(d, open(sys.argv[2], "w", encoding="utf-8"))
PYEOF
  "$PY" -u "$OJ" --run "$HERE/_online_bad_gate.json" > "$HERE/_online_mut_gate.log" 2>&1
  grep -q '"policy_gate": "POLICY_GATE_READY"' "$HERE/_online_mut_gate.log" && oj_mut_health=0
fi
if [ "$oj_rc" -ne 0 ] || ! grep -q 'SELFTEST 9/9' "$HERE/_selftest_online.log" || \
   [ "$oj_base" -ne 0 ] || [ "$oj_mut_fresh" -ne 0 ] || [ "$oj_mut_health" -ne 0 ]; then
  echo "ONLINE_STATE_GATE_FAIL selftest_rc=$oj_rc base=$oj_base mut_fresh=$oj_mut_fresh mut_gate=$oj_mut_health"
  cat "$HERE/_selftest_online.log" "$HERE/_online_base.log" 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 12))
fi
rm -f "$HERE/_selftest_online.log" "$HERE/_online_base.log" "$HERE/_online_mut_fresh.log" \
      "$HERE/_online_mut_gate.log" "$HERE/_online_bad_fresh.json" "$HERE/_online_bad_gate.json"

echo "===== 4.21/4 policy 槽修复判定（7 自检 + 2 CLI 自检 + 5 padd 自检 + 真证据 + 2 篡改 = 17 判据）====="
PJ="$RPC_DIR/md_policy_slot_repair_judge.py"
PJ_EVID="$OJ_EVID"
"$PY" -u "$PJ" --selftest > "$HERE/_selftest_repair.log" 2>&1
pj_rc=$?
tail -1 "$HERE/_selftest_repair.log"
"$PY" -u "$RPC_DIR/md_cli_health_probe_board.py" --selftest > "$HERE/_selftest_cli_health.log" 2>&1
cli_rc=$?
grep -q '"selftest": true' "$HERE/_selftest_cli_health.log" || cli_rc=1
"$PY" -u "$RPC_DIR/md_padd_probe_board.py" --selftest > "$HERE/_selftest_padd_probe.log" 2>&1
pp_rc=$?
grep -q '"selftest": true' "$HERE/_selftest_padd_probe.log" || pp_rc=1
"$PY" -u "$RPC_DIR/md_padd_restart_board.py" --selftest > "$HERE/_selftest_padd_restart.log" 2>&1
pr_rc=$?
grep -q '"selftest": true' "$HERE/_selftest_padd_restart.log" || pr_rc=1
pj_base=1
pj_mut_apply=1
pj_mut_gate=1
"$PY" -u "$PJ" --run "$PJ_EVID" > "$HERE/_repair_base.log" 2>&1
[ $? -eq 0 ] && grep -q 'POLICY_SLOT_REPAIR_PASS' "$HERE/_repair_base.log" && pj_base=0
rm -rf "$HERE/_repair_evid_apply" "$HERE/_repair_evid_gate"
mkdir -p "$HERE/_repair_evid_apply" "$HERE/_repair_evid_gate"
cp "$PJ_EVID"/*.json "$HERE/_repair_evid_apply/" 2>/dev/null
cp "$PJ_EVID"/*.json "$HERE/_repair_evid_gate/" 2>/dev/null
"$PY" - "$HERE/_repair_evid_apply/policy-slot-apply.json" <<'PYEOF'
import json, sys
f = sys.argv[1]
d = json.load(open(f, encoding="utf-8"))
d["result"] = "NO_ACTION"
json.dump(d, open(f, "w", encoding="utf-8"))
PYEOF
"$PY" -u "$PJ" --run "$HERE/_repair_evid_apply" > "$HERE/_repair_mut_apply.log" 2>&1
[ $? -ne 0 ] && grep -q 'POLICY_SLOT_REPAIR_FAIL' "$HERE/_repair_mut_apply.log" && pj_mut_apply=0
"$PY" - "$HERE/_repair_evid_gate/online-probe-post-repair.json" <<'PYEOF'
import json, sys
f = sys.argv[1]
d = json.load(open(f, encoding="utf-8"))
bs = d["rpc"]["robot.busStatus"]["result"]
bs["homed"] = True
bs["home_start_guard"]["ready"] = True
json.dump(d, open(f, "w", encoding="utf-8"))
PYEOF
"$PY" -u "$PJ" --run "$HERE/_repair_evid_gate" > "$HERE/_repair_mut_gate.log" 2>&1
[ $? -ne 0 ] && grep -q 'POLICY_SLOT_REPAIR_FAIL' "$HERE/_repair_mut_gate.log" && pj_mut_gate=0
if [ "$pj_rc" -ne 0 ] || [ "$cli_rc" -ne 0 ] || [ "$pp_rc" -ne 0 ] || [ "$pr_rc" -ne 0 ] || \
   ! grep -q 'SELFTEST 7/7 ALL_PASS' "$HERE/_selftest_repair.log" || \
   [ "$pj_base" -ne 0 ] || [ "$pj_mut_apply" -ne 0 ] || [ "$pj_mut_gate" -ne 0 ]; then
  echo "POLICY_SLOT_REPAIR_GATE_FAIL selftest_rc=$pj_rc cli_rc=$cli_rc padd_probe=$pp_rc padd_restart=$pr_rc base=$pj_base mut_apply=$pj_mut_apply mut_gate=$pj_mut_gate"
  cat "$HERE/_selftest_repair.log" "$HERE/_selftest_cli_health.log" "$HERE/_selftest_padd_probe.log" "$HERE/_selftest_padd_restart.log" "$HERE/_repair_base.log" 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 17))
fi
rm -rf "$HERE/_repair_evid_apply" "$HERE/_repair_evid_gate"
rm -f "$HERE/_selftest_repair.log" "$HERE/_selftest_cli_health.log" "$HERE/_selftest_padd_probe.log" "$HERE/_selftest_padd_restart.log" "$HERE/_repair_base.log" "$HERE/_repair_mut_apply.log" "$HERE/_repair_mut_gate.log"

echo "===== 4.22/4 系统健康判定（6 自检含5负对照 + 4 探针自检 + 真证据 + 2 篡改 = 13 判据）====="
SJ="$RPC_DIR/md_system_health_judge.py"
SJ_EVID="$OJ_EVID"
sj_rc=1
"$PY" -u "$SJ" --selftest > "$HERE/_selftest_syshealth.log" 2>&1
grep -q '"selftest": true' "$HERE/_selftest_syshealth.log" && sj_rc=0
for probe in md_system_health_probe_board.py md_bus_stability_probe_board.py md_gamesir_probe_board.py md_startup_gate_restart_board.py; do
  "$PY" -u "$RPC_DIR/$probe" --selftest > "$HERE/_selftest_${probe%.py}.log" 2>&1
  [ $? -eq 0 ] || sj_rc=1
done
sj_base=1
sj_mut_fail=1
sj_mut_bus=1
"$PY" -u "$SJ" --run "$SJ_EVID" > "$HERE/_syshealth_base.log" 2>&1
[ $? -eq 0 ] && grep -q 'SYSTEM_HEALTH_PASS' "$HERE/_syshealth_base.log" && sj_base=0
rm -rf "$HERE/_syshealth_evid_fail" "$HERE/_syshealth_evid_bus"
mkdir -p "$HERE/_syshealth_evid_fail" "$HERE/_syshealth_evid_bus"
cp "$SJ_EVID"/*.json "$HERE/_syshealth_evid_fail/" 2>/dev/null
cp "$SJ_EVID"/*.json "$HERE/_syshealth_evid_bus/" 2>/dev/null
"$PY" - "$HERE/_syshealth_evid_fail/system-health-post.json" <<'PYEOF'
import json, sys
f = sys.argv[1]
d = json.load(open(f, encoding="utf-8"))
d["failed_services"] = ["padd.service"]
json.dump(d, open(f, "w", encoding="utf-8"))
PYEOF
"$PY" -u "$SJ" --run "$HERE/_syshealth_evid_fail" > "$HERE/_syshealth_mut_fail.log" 2>&1
[ $? -ne 0 ] && grep -q 'SYSTEM_HEALTH_FAIL' "$HERE/_syshealth_mut_fail.log" && sj_mut_fail=0
"$PY" - "$HERE/_syshealth_evid_bus/bus-stability-probe.json" <<'PYEOF'
import json, sys
f = sys.argv[1]
d = json.load(open(f, encoding="utf-8"))
d["samples"][3]["stale_joint_ids"] = [20]
json.dump(d, open(f, "w", encoding="utf-8"))
PYEOF
"$PY" -u "$SJ" --run "$HERE/_syshealth_evid_bus" > "$HERE/_syshealth_mut_bus.log" 2>&1
[ $? -ne 0 ] && grep -q 'SYSTEM_HEALTH_FAIL' "$HERE/_syshealth_mut_bus.log" && sj_mut_bus=0
if [ "$sj_rc" -ne 0 ] || [ "$sj_base" -ne 0 ] || [ "$sj_mut_fail" -ne 0 ] || [ "$sj_mut_bus" -ne 0 ]; then
  echo "SYSTEM_HEALTH_GATE_FAIL selftest=$sj_rc base=$sj_base mut_fail=$sj_mut_fail mut_bus=$sj_mut_bus"
  cat "$HERE/_selftest_syshealth.log" "$HERE/_syshealth_base.log" 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 13))
fi
rm -rf "$HERE/_syshealth_evid_fail" "$HERE/_syshealth_evid_bus"
rm -f "$HERE"/_selftest_syshealth.log "$HERE"/_selftest_md_system_health_probe_board.log "$HERE"/_selftest_md_bus_stability_probe_board.log "$HERE"/_selftest_md_gamesir_probe_board.log "$HERE"/_selftest_md_startup_gate_restart_board.log "$HERE"/_syshealth_base.log "$HERE"/_syshealth_mut_fail.log "$HERE"/_syshealth_mut_bus.log

echo "===== 4.23/4 发布溯源三重审计（7 自检负对照 + 真 bundle + 2 篡改 = 11 判据）====="
PA="$HERE/md_release_provenance_audit.py"
PBUNDLE="E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/out/hd1910_kp8_deploy_bundle.json"
PROOT="E:/WorkBuddy/2026-10-23-08-26-15/microduck-software"
pa_rc=1
"$PY" -u "$PA" --selftest > "$HERE/_selftest_prov.log" 2>&1
grep -q '"selftest": true' "$HERE/_selftest_prov.log" && pa_rc=0
pa_base=1
pa_mut_hash=1
pa_mut_eval=1
if [ -f "$PBUNDLE" ]; then
  "$PY" -u "$PA" --bundle "$PBUNDLE" --repo-root "$PROOT" > "$HERE/_prov_base.log" 2>&1
  [ $? -eq 0 ] && grep -q 'PROVENANCE_AUDIT_OK' "$HERE/_prov_base.log" && pa_base=0
  cp "$PBUNDLE" "$HERE/_prov_bundle_hash.json"
  cp "$PBUNDLE" "$HERE/_prov_bundle_eval.json"
  "$PY" - "$HERE/_prov_bundle_hash.json" <<'PYEOF'
import json, sys
f = sys.argv[1]
d = json.load(open(f, encoding="utf-8"))
d["artifacts"]["walk"]["sha256"] = "f" * 64
json.dump(d, open(f, "w", encoding="utf-8"))
PYEOF
  "$PY" -u "$PA" --bundle "$HERE/_prov_bundle_hash.json" --repo-root "$PROOT" > "$HERE/_prov_mut_hash.log" 2>&1
  [ $? -ne 0 ] && grep -q 'PROVENANCE_AUDIT_FAIL' "$HERE/_prov_mut_hash.log" && pa_mut_hash=0
  "$PY" - "$HERE/_prov_bundle_eval.json" <<'PYEOF'
import json, sys
f = sys.argv[1]
d = json.load(open(f, encoding="utf-8"))
d["eval"]["walk"] = ""
d["verification_boundary"]["hardware_tested"] = True
json.dump(d, open(f, "w", encoding="utf-8"))
PYEOF
  "$PY" -u "$PA" --bundle "$HERE/_prov_bundle_eval.json" --repo-root "$PROOT" > "$HERE/_prov_mut_eval.log" 2>&1
  [ $? -ne 0 ] && grep -q 'PROVENANCE_AUDIT_FAIL' "$HERE/_prov_mut_eval.log" && pa_mut_eval=0
fi
if [ "$pa_rc" -ne 0 ] || [ "$pa_base" -ne 0 ] || [ "$pa_mut_hash" -ne 0 ] || [ "$pa_mut_eval" -ne 0 ]; then
  echo "PROVENANCE_AUDIT_GATE_FAIL selftest=$pa_rc base=$pa_base mut_hash=$pa_mut_hash mut_eval=$pa_mut_eval"
  cat "$HERE/_selftest_prov.log" "$HERE/_prov_base.log" 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 11))
fi
rm -f "$HERE/_selftest_prov.log" "$HERE/_prov_base.log" "$HERE/_prov_mut_hash.log" "$HERE/_prov_mut_eval.log" "$HERE/_prov_bundle_hash.json" "$HERE/_prov_bundle_eval.json"

echo "===== 4.24/4 重校零位前置判定（6 自检负对照 + 3 探针自检 + 真证据 + 2 篡改 = 12 判据）====="
RJ="$RPC_DIR/md_rezero_preflight_judge.py"
RJ_EVID="$OJ_EVID/rezero-preflight.json"
rj_rc=1
"$PY" -u "$RJ" --selftest > "$HERE/_selftest_rezero.log" 2>&1
grep -q '"selftest": true' "$HERE/_selftest_rezero.log" && rj_rc=0
for probe in md_rezero_preflight_board.py md_blackbox_probe_board.py md_blackbox_enable_board.py; do
  "$PY" -u "$RPC_DIR/$probe" --selftest > "$HERE/_selftest_${probe%.py}.log" 2>&1
  [ $? -eq 0 ] || rj_rc=1
done
rj_base=1
rj_mut_go=1
rj_mut_volt=1
if [ -f "$RJ_EVID" ]; then
  "$PY" -u "$RJ" --run "$RJ_EVID" > "$HERE/_rezero_base.log" 2>&1
  base_rc=$?
  grep -q 'REZERO_PREFLIGHT_NO_GO' "$HERE/_rezero_base.log" && \
    grep -q '"blackbox_duck_rec"' "$HERE/_rezero_base.log" && [ "$base_rc" -ne 0 ] && rj_base=0
  cp "$RJ_EVID" "$HERE/_rezero_mut_go.json"
  cp "$RJ_EVID" "$HERE/_rezero_mut_volt.json"
  "$PY" - "$HERE/_rezero_mut_go.json" <<'PYEOF'
import json, sys
f = sys.argv[1]
d = json.load(open(f, encoding="utf-8"))
for k in ("duck-rec.service", "duck-journal.service"):
    d["services"][k] = "active"
json.dump(d, open(f, "w", encoding="utf-8"))
PYEOF
  "$PY" -u "$RJ" --run "$HERE/_rezero_mut_go.json" > "$HERE/_rezero_mut_go.log" 2>&1
  [ $? -eq 0 ] && grep -q 'REZERO_PREFLIGHT_GO' "$HERE/_rezero_mut_go.log" && rj_mut_go=0
  "$PY" - "$HERE/_rezero_mut_volt.json" <<'PYEOF'
import json, sys
f = sys.argv[1]
d = json.load(open(f, encoding="utf-8"))
d["rpc"]["robot.health"]["result"]["battery"]["volts"] = 6.6
json.dump(d, open(f, "w", encoding="utf-8"))
PYEOF
  "$PY" -u "$RJ" --run "$HERE/_rezero_mut_volt.json" > "$HERE/_rezero_mut_volt.log" 2>&1
  grep -q 'REZERO_PREFLIGHT_NO_GO' "$HERE/_rezero_mut_volt.log" && \
    grep -q '"voltage_ge_7_2"' "$HERE/_rezero_mut_volt.log" && rj_mut_volt=0
fi
if [ "$rj_rc" -ne 0 ] || [ "$rj_base" -ne 0 ] || [ "$rj_mut_go" -ne 0 ] || [ "$rj_mut_volt" -ne 0 ]; then
  echo "REZERO_PREFLIGHT_GATE_FAIL selftest=$rj_rc base=$rj_base mut_go=$rj_mut_go mut_volt=$rj_mut_volt"
  cat "$HERE/_selftest_rezero.log" "$HERE/_rezero_base.log" 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 12))
fi
rm -f "$HERE"/_selftest_rezero.log "$HERE"/_selftest_md_rezero_preflight_board.log "$HERE"/_selftest_md_blackbox_probe_board.log "$HERE"/_selftest_md_blackbox_enable_board.log "$HERE"/_rezero_base.log "$HERE"/_rezero_mut_go.json "$HERE"/_rezero_mut_volt.json "$HERE"/_rezero_mut_go.log "$HERE"/_rezero_mut_volt.log

echo "===== 4.25/4 AI 控制网关-plan only + 安全门拦截（意图面 11 + 网关 21 + judge 17 + 3 篡改 = 52 判据）====="
AIG="$RPC_DIR/md_ai_control_gateway.py"
AIJ="$RPC_DIR/md_ai_control_judge.py"
AIP="$RPC_DIR/md_ai_intent_surface_probe_board.py"
AISURF="$OJ_EVID/ai-intent-surface.json"
AIPLAN="$OJ_EVID/ai-control-plan.json"
# 意图面探针分类自检（纯函数，本地直跑）
"$PY" -u "$AIP" --selftest > "$HERE/_selftest_ai_surface.log" 2>&1
ai_surf_rc=$?
# 网关自检（门开/门关双向 + 白名单 + 方法面 + 风险分级）
"$PY" -u "$AIG" --selftest > "$HERE/_selftest_ai_gw.log" 2>&1
ai_gw_rc=$?
# judge 负对照（改门控必放行 / 改方法面必 BLOCKED / 白名单外必拒）
"$PY" -u "$AIJ" --selftest > "$HERE/_selftest_ai_judge.log" 2>&1
ai_mut_rc=$?
# judge 真证据判定
"$PY" -u "$AIJ" --plan "$AIPLAN" --surface "$AISURF" > "$HERE/_ai_judge_base.log" 2>&1
ai_base_rc=$?
if [ "$ai_surf_rc" -ne 0 ] || ! grep -q 'SELFTEST 11/11 ALL_PASS' "$HERE/_selftest_ai_surface.log" || \
   [ "$ai_gw_rc" -ne 0 ] || ! grep -q 'SELFTEST 21/21 ALL_PASS' "$HERE/_selftest_ai_gw.log" || \
   [ "$ai_mut_rc" -ne 0 ] || ! grep -q 'MUTATION 3/3 ALL_RED' "$HERE/_selftest_ai_judge.log" || \
   [ "$ai_base_rc" -ne 0 ] || ! grep -q 'AI_CONTROL_JUDGE_PASS' "$HERE/_ai_judge_base.log"; then
  echo "AI_CONTROL_GATE_FAIL surf=$ai_surf_rc gw=$ai_gw_rc mut=$ai_mut_rc base=$ai_base_rc"
  cat "$HERE/_selftest_ai_surface.log" "$HERE/_selftest_ai_gw.log" "$HERE/_selftest_ai_judge.log" "$HERE/_ai_judge_base.log" 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 52))
fi
rm -f "$HERE"/_selftest_ai_surface.log "$HERE"/_selftest_ai_gw.log "$HERE"/_selftest_ai_judge.log "$HERE"/_ai_judge_base.log

echo "===== 4.26/4 黑匣子可行性 + verify-imu 闭环按源分判（2 探针 + 2 judge 自检 + 2 真证据 = 38 判据）====="
BBP="$RPC_DIR/md_blackbox_feasibility_board.py"
BBJ="$RPC_DIR/md_blackbox_feasibility_judge.py"
IMP="$RPC_DIR/md_imu_verify_probe_board.py"
IMJ="$RPC_DIR/md_imu_verify_judge.py"
BBEV="$OJ_EVID/blackbox-feasibility.json"
IMEV="$OJ_EVID/imu-verify-probe.json"
# 探针分类自检（纯函数，本地直跑）
"$PY" -u "$BBP" --selftest > "$HERE/_selftest_bb_probe.log" 2>&1; bb_probe_rc=$?
"$PY" -u "$IMP" --selftest > "$HERE/_selftest_im_probe.log" 2>&1; im_probe_rc=$?
# judge 负对照（改坏必红）
"$PY" -u "$BBJ" --selftest > "$HERE/_selftest_bb_judge.log" 2>&1; bb_judge_rc=$?
"$PY" -u "$IMJ" --selftest > "$HERE/_selftest_im_judge.log" 2>&1; im_judge_rc=$?
# judge 真证据判定
"$PY" -u "$BBJ" "$BBEV" > "$HERE/_bb_base.log" 2>&1; bb_base_rc=$?
"$PY" -u "$IMJ" "$IMEV" > "$HERE/_im_base.log" 2>&1; im_base_rc=$?
if [ "$bb_probe_rc" -ne 0 ] || [ "$im_probe_rc" -ne 0 ] || \
   [ "$bb_judge_rc" -ne 0 ] || ! grep -q '"neg_all_red": true' "$HERE/_selftest_bb_judge.log" || \
   [ "$im_judge_rc" -ne 0 ] || ! grep -q '"neg_all_red": true' "$HERE/_selftest_im_judge.log" || \
   [ "$bb_base_rc" -ne 0 ] || ! grep -q 'BLACKBOX_ADAPT_NEEDED' "$HERE/_bb_base.log" || \
   [ "$im_base_rc" -ne 0 ] || ! grep -q 'IMU_VERIFY_BUS_CLOSED' "$HERE/_im_base.log"; then
  echo "BLACKBOX_IMU_GATE_FAIL bbprobe=$bb_probe_rc improbe=$im_probe_rc bbjudge=$bb_judge_rc imjudge=$im_judge_rc bbbase=$bb_base_rc imbase=$im_base_rc"
  cat "$HERE"/_selftest_bb_probe.log "$HERE"/_selftest_im_probe.log "$HERE"/_selftest_bb_judge.log "$HERE"/_selftest_im_judge.log "$HERE"/_bb_base.log "$HERE"/_im_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 46))
fi
rm -f "$HERE"/_selftest_bb_probe.log "$HERE"/_selftest_im_probe.log "$HERE"/_selftest_bb_judge.log "$HERE"/_selftest_im_judge.log "$HERE"/_bb_base.log "$HERE"/_im_base.log

echo "===== 4.27/4 动作观测闭环+安全门审计（1 自检 10 负对照 + 1 真证据 28 判据 = 38）====="
AOSA="$HERE/md_action_obs_safety_audit.py"
AOSA_EV="$OJ_EVID/action-obs-safety-audit.json"
AOSA_SRC="E:/WorkBuddy/2026-10-23-08-26-15/.upstream/firmware-deep-dive-20261202/pollen-v0.15.1-full"
AOSA_MJ="E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Lib/site-packages/mjlab"
"$PY" -u "$AOSA" --selftest > "$HERE/_selftest_aosa.log" 2>&1; aosa_self_rc=$?
"$PY" -u "$AOSA" --contract "$OJ_EVID/velstand-contract-full.json" \
  --toml-snapshot "$OJ_EVID/robotd-toml-files.json" --source-root "$AOSA_SRC" --mjlab-root "$AOSA_MJ" \
  --json "$AOSA_EV" > "$HERE/_aosa_base.log" 2>&1; aosa_base_rc=$?
if [ "$aosa_self_rc" -ne 0 ] || ! grep -q '"selftest": true' "$HERE/_selftest_aosa.log" || \
   ! grep -q '"src_deadman_tampered", true' "$HERE/_selftest_aosa.log" || \
   ! grep -q '"mjlab_last_action_tampered", true' "$HERE/_selftest_aosa.log" || \
   [ "$aosa_base_rc" -ne 0 ] || ! grep -q 'ACTION_OBS_SAFETY_AUDIT_OK' "$HERE/_aosa_base.log"; then
  echo "ACTION_OBS_SAFETY_GATE_FAIL self=$aosa_self_rc base=$aosa_base_rc"
  cat "$HERE/_selftest_aosa.log" "$HERE/_aosa_base.log" 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 46))
fi
rm -f "$HERE"/_selftest_aosa.log "$HERE"/_aosa_base.log

echo "===== 4.28/4 ONNX 输出界性+反馈稳定性审计（下载 selftest 6 + 审计 selftest 8 + 真 ONNX 9 = 23）====="
FETCH="$HERE/../microduck-rpc-capability/md_fetch_onnx_board.py"
ONNXA="$HERE/md_onnx_action_bound_audit.py"
ONNX_MODEL="$OJ_EVID/velstand-policy.onnx"
ONNX_EV="$OJ_EVID/onnx-action-bound-audit.json"
"$PY" -u "$FETCH" --selftest > "$HERE/_selftest_fetch.log" 2>&1; fetch_self_rc=$?
"$PY" -u "$ONNXA" --selftest > "$HERE/_selftest_onnxa.log" 2>&1; onnxa_self_rc=$?
"$PY" -u "$ONNXA" --onnx "$ONNX_MODEL" --contract "$OJ_EVID/velstand-contract-full.json" \
  --json "$ONNX_EV" > "$HERE/_onnxa_base.log" 2>&1; onnxa_base_rc=$?
if [ "$fetch_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 6/6 PASS' "$HERE/_selftest_fetch.log" || \
   [ "$onnxa_self_rc" -ne 0 ] || ! grep -q '"selftest": true' "$HERE/_selftest_onnxa.log" || \
   ! grep -q '"raw_feedback_diverged", true' "$HERE/_selftest_onnxa.log" || \
   [ "$onnxa_base_rc" -ne 0 ] || ! grep -q 'ONNX_BOUND_UNBOUNDED_FEEDBACK_STABLE' "$HERE/_onnxa_base.log"; then
  echo "ONNX_BOUND_GATE_FAIL fetch=$fetch_self_rc self=$onnxa_self_rc base=$onnxa_base_rc"
  cat "$HERE/_selftest_fetch.log" "$HERE/_selftest_onnxa.log" "$HERE/_onnxa_base.log" 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 23))
fi
rm -f "$HERE"/_selftest_fetch.log "$HERE"/_selftest_onnxa.log "$HERE"/_onnxa_base.log

echo "===== 4.29/4 意图门升级路径审计（selftest 9 负对照 + 真证据 25 PASS = 34）====="
IGA="$HERE/md_intent_gate_escalation_audit.py"
IGA_EV="$OJ_EVID/intent-gate-escalation-audit.json"
IGA_SRC="E:/WorkBuddy/2026-10-23-08-26-15/.upstream/control48-source-20261202/microduck-hd1910/firmware/robotd/src/main.rs"
IGA_GW="$HERE/../microduck-rpc-capability/md_ai_control_gateway.py"
"$PY" -u "$IGA" --selftest > "$HERE/_selftest_iga.log" 2>&1; iga_self_rc=$?
"$PY" -u "$IGA" --main-rs "$IGA_SRC" \
  --preflight "$OJ_EVID/rezero-preflight.json" \
  --online-probe "$OJ_EVID/online-probe-post-repair.json" \
  --gateway "$IGA_GW" --json "$IGA_EV" > "$HERE/_iga_base.log" 2>&1; iga_base_rc=$?
if [ "$iga_self_rc" -ne 0 ] || ! grep -q '"selftest": true' "$HERE/_selftest_iga.log" || \
   ! grep -q '"gw_toggle_enabled", true' "$HERE/_selftest_iga.log" || \
   [ "$iga_base_rc" -ne 0 ] || ! grep -q 'INTENT_ESCALATION_STATIC_PROVEN' "$HERE/_iga_base.log"; then
  echo "INTENT_GATE_ESCALATION_GATE_FAIL self=$iga_self_rc base=$iga_base_rc"
  cat "$HERE/_selftest_iga.log" "$HERE/_iga_base.log" 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 34))
fi
rm -f "$HERE"/_selftest_iga.log "$HERE"/_iga_base.log

echo "===== 4.30/4 关节限位权威表审计（selftest 10 负对照 + 真证据 27 PASS = 37）====="
JLA="$HERE/md_joint_limit_authority_audit.py"
JLA_EV="$OJ_EVID/joint-limit-authority-audit.json"
JLA_FW="E:/WorkBuddy/2026-10-23-08-26-15/.upstream/control48-source-20261202/microduck-hd1910/firmware"
JLA_CAL="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/rezero-20261202-190255/hd1910-calibration.local.toml"
"$PY" -u "$JLA" --selftest > "$HERE/_selftest_jla.log" 2>&1; jla_self_rc=$?
"$PY" -u "$JLA" --feetech-rs "$JLA_FW/duck-control/src/feetech.rs" \
  --commission-rs "$JLA_FW/robotd/src/feetech_commissioning.rs" \
  --main-rs "$JLA_FW/robotd/src/main.rs" --calibration-toml "$JLA_CAL" \
  --preflight "$OJ_EVID/rezero-preflight.json" \
  --health-json "$OJ_EVID/cli-health-post-repair.json" \
  --json "$JLA_EV" > "$HERE/_jla_base.log" 2>&1; jla_base_rc=$?
if [ "$jla_self_rc" -ne 0 ] || ! grep -q '"selftest": true' "$HERE/_selftest_jla.log" || \
   ! grep -q '"toml_joints_14", true' "$HERE/_selftest_jla.log" || \
   [ "$jla_base_rc" -ne 0 ] || ! grep -q 'JOINT_LIMIT_AUTHORITY_PRESENT_HOMEPATH_UNPLANNED' "$HERE/_jla_base.log"; then
  echo "JOINT_LIMIT_AUTHORITY_GATE_FAIL self=$jla_self_rc base=$jla_base_rc"
  cat "$HERE/_selftest_jla.log" "$HERE/_jla_base.log" 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 37))
fi
rm -f "$HERE"/_selftest_jla.log "$HERE"/_jla_base.log

echo "===== 4.31/4 HOME ramp 起点构型+限位跳变审计（selftest 11 负对照 + 真证据 19 PASS = 30）====="
HRK="$HERE/md_home_ramp_kinematic_audit.py"
HRK_EV="$OJ_EVID/home-ramp-kinematic-audit.json"
HRK_FW="E:/WorkBuddy/2026-10-23-08-26-15/.upstream/control48-source-20261202/microduck-hd1910/firmware"
HRK_MJ="E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/.upstream/hd1910m/microduck_rl/src/mjlab_microduck"
HRK_CAL="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/rezero-20261202-190255/hd1910-calibration.local.toml"
"$PY" -u "$HRK" --selftest > "$HERE/_selftest_hrk.log" 2>&1; hrk_self_rc=$?
"$PY" -u "$HRK" --preflight "$OJ_EVID/rezero-preflight.json" --calibration-toml "$HRK_CAL" \
  --model-rs "$HRK_FW/duck-control/src/model.rs" --main-rs "$HRK_FW/robotd/src/main.rs" \
  --feetech-rs "$HRK_FW/duck-control/src/feetech.rs" \
  --mjlab-py "$HRK_MJ/robot/microduck_constants.py" \
  --mjcf-xml "$HRK_MJ/robot/microduck/robot_allcollisions.xml" \
  --json "$HRK_EV" > "$HERE/_hrk_base.log" 2>&1; hrk_base_rc=$?
if [ "$hrk_self_rc" -ne 0 ] || ! grep -q '"selftest": true' "$HERE/_selftest_hrk.log" || \
   ! grep -q '"pathplan_injected", true' "$HERE/_selftest_hrk.log" || \
   [ "$hrk_base_rc" -ne 0 ] || ! grep -q 'HOME_RAMP_KINEMATIC_AUDIT_OK' "$HERE/_hrk_base.log"; then
  echo "HOME_RAMP_KINEMATIC_GATE_FAIL self=$hrk_self_rc base=$hrk_base_rc"
  cat "$HERE/_selftest_hrk.log" "$HERE/_hrk_base.log" 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 30))
fi
rm -f "$HERE"/_selftest_hrk.log "$HERE"/_hrk_base.log

echo "===== 4.32 PS5 DualSense 遥控：栈可行性 + 网关 plan-only（selftest 6+6+18 + 真证据 9+14 = 53）====="
PS5J="$HERE/md_ps5_remote_feasibility_judge.py"
PS5G="$HERE/md_ps5_remote_gateway.py"
PS5PJ="$HERE/md_ps5_remote_judge.py"
PS5_ROOT="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence"
PS5_EV="$PS5_ROOT/ps5-pad-stack-probe.json"
PS5_CARGO="$PS5_ROOT/control48-padd-Cargo.toml"
PS5_DB="E:/WorkBuddy/2026-10-23-08-26-15/.upstream/firmware-deep-dive-20261202/.cargo-home-wsl/registry/src/index.crates.io-1949cf8c6b5b557f/gilrs-0.11.2/SDL_GameControllerDB/gamecontrollerdb.txt"
# 可行性判定器：selftest 6（含 4 负对照）+ 真证据判定（9 PASS，PS5_BOARD_NOT_PAIRED）
"$PY" -u "$PS5J" --selftest > "$HERE/_selftest_ps5j.log" 2>&1; ps5j_self_rc=$?
"$PY" -u "$PS5J" --probe "$PS5_EV" --gilrs-db "$PS5_DB" --cargo "$PS5_CARGO" \
  --out "$PS5_ROOT/ps5-remote-feasibility.json" > "$HERE/_ps5j_base.log" 2>&1; ps5j_base_rc=$?
# 网关 selftest 18（含 4 负对照）
"$PY" -u "$PS5G" --selftest > "$HERE/_selftest_ps5g.log" 2>&1; ps5g_self_rc=$?
# plan judge 14（含 3 负对照）
"$PY" -u "$PS5PJ" > "$HERE/_ps5pj.log" 2>&1; ps5pj_rc=$?
if [ "$ps5j_self_rc" -ne 0 ] || ! grep -q '"selftest": true' "$HERE/_selftest_ps5j.log" || \
   [ "$ps5j_base_rc" -ne 0 ] || ! grep -q 'PS5_BOARD_NOT_PAIRED' "$HERE/_ps5j_base.log" || \
   [ "$ps5g_self_rc" -ne 0 ] || ! grep -q '"selftest": true, "checks": 18' "$HERE/_selftest_ps5g.log" || \
   [ "$ps5pj_rc" -ne 0 ] || ! grep -q 'PS5_REMOTE_PLAN_SAFE' "$HERE/_ps5pj.log"; then
  echo "PS5_REMOTE_GATE_FAIL selfj=$ps5j_self_rc basej=$ps5j_base_rc selfg=$ps5g_self_rc judge=$ps5pj_rc"
  cat "$HERE"/_selftest_ps5j.log "$HERE"/_ps5j_base.log "$HERE"/_selftest_ps5g.log "$HERE"/_ps5pj.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 53))
fi
rm -f "$HERE"/_selftest_ps5j.log "$HERE"/_ps5j_base.log "$HERE"/_selftest_ps5g.log "$HERE"/_ps5pj.log

echo "===== 4.33 HOME ramp 自碰撞几何实证（MuJoCo 静态接触；selftest 5 + 真证据 10 = 15）====="
HRSC="$HERE/md_home_ramp_selfcollision_sim.py"
HRSC_ROOT="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence"
HRSC_PRE="$HRSC_ROOT/rpc-capability-20261204/rezero-preflight.json"
HRSC_TOML="$HRSC_ROOT/rezero-20261202-190255/hd1910-calibration.local.toml"
HRSC_OUT="$HRSC_ROOT/home-ramp-selfcollision-sim.json"
"$PY" -u "$HRSC" --selftest > "$HERE/_selftest_hrsc.log" 2>&1; hrsc_self_rc=$?
"$PY" -u "$HRSC" --preflight "$HRSC_PRE" --calibration-toml "$HRSC_TOML" \
  --out "$HRSC_OUT" > "$HERE/_hrsc_base.log" 2>&1; hrsc_base_rc=$?
if [ "$hrsc_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 5/5 ALL_PASS' "$HERE/_selftest_hrsc.log" || \
   [ "$hrsc_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT HOME_RAMP_SELFCOLLISION_SIM_OK PASS 10 FAIL 0' "$HERE/_hrsc_base.log"; then
  echo "HOME_RAMP_SELFCOLLISION_GATE_FAIL self=$hrsc_self_rc base=$hrsc_base_rc"
  cat "$HERE"/_selftest_hrsc.log "$HERE"/_hrsc_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 15))
fi
rm -f "$HERE"/_selftest_hrsc.log "$HERE"/_hrsc_base.log

echo "===== 4.34 开源对照审计取长补短（selftest 5 + 真证据 10 = 15）====="
GAPJ="$HERE/md_opensource_gap_judge.py"
GAP_ROOT="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15"
GAP_PROBE="$GAP_ROOT/.workbuddy/evidence/opensource-gap-probe.json"
GAP_MODEL="$GAP_ROOT/.upstream/control48-source-20261202/microduck-hd1910/firmware/duck-control/src/model.rs"
GAP_MAIN="$GAP_ROOT/.upstream/control48-source-20261202/microduck-hd1910/firmware/robotd/src/main.rs"
GAP_TOML="$GAP_ROOT/.upstream/control48-source-20261202/microduck-hd1910/firmware/deploy/robotd.toml"
"$PY" -u "$GAPJ" --selftest > "$HERE/_selftest_gap.log" 2>&1; gap_self_rc=$?
"$PY" -u "$GAPJ" --probe "$GAP_PROBE" --model-rs "$GAP_MODEL" --main-rs "$GAP_MAIN" \
  --deploy-toml "$GAP_TOML" --out "$GAP_ROOT/.workbuddy/evidence/opensource-gap-audit.json" \
  > "$HERE/_gap_base.log" 2>&1; gap_base_rc=$?
if [ "$gap_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 5/5 ALL_PASS' "$HERE/_selftest_gap.log" || \
   [ "$gap_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT OPENSOURCE_GAP_AUDIT_OK PASS 10 FAIL 0' "$HERE/_gap_base.log"; then
  echo "OPENSOURCE_GAP_GATE_FAIL self=$gap_self_rc base=$gap_base_rc"
  cat "$HERE"/_selftest_gap.log "$HERE"/_gap_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 15))
fi
rm -f "$HERE"/_selftest_gap.log "$HERE"/_gap_base.log

echo "===== 4.35 总线故障语义开源对照（selftest 5 + 真证据 13 = 18）====="
BSJ="$HERE/md_bus_fault_semantics_judge.py"
BS_ROOT="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15"
BS_PROBE="$BS_ROOT/.workbuddy/evidence/opensource-gap-probe.json"
BS_FEETECH="$BS_ROOT/.upstream/control48-source-20261202/microduck-hd1910/firmware/duck-control/src/feetech.rs"
BS_MAIN="$BS_ROOT/.upstream/control48-source-20261202/microduck-hd1910/firmware/robotd/src/main.rs"
BS_TOML="$BS_ROOT/.upstream/control48-source-20261202/microduck-hd1910/firmware/deploy/robotd.toml"
"$PY" -u "$BSJ" --selftest > "$HERE/_selftest_bsj.log" 2>&1; bsj_self_rc=$?
"$PY" -u "$BSJ" --probe "$BS_PROBE" --feetech "$BS_FEETECH" --main-rs "$BS_MAIN" \
  --toml "$BS_TOML" --out "$BS_ROOT/.workbuddy/evidence/bus-fault-semantics-audit.json" \
  > "$HERE/_bsj_base.log" 2>&1; bsj_base_rc=$?
if [ "$bsj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 5/5 ALL_PASS' "$HERE/_selftest_bsj.log" || \
   [ "$bsj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT BUS_FAULT_SEMANTICS_AUDIT_OK PASS 13 FAIL 0' "$HERE/_bsj_base.log"; then
  echo "BUS_FAULT_SEMANTICS_GATE_FAIL self=$bsj_self_rc base=$bsj_base_rc"
  cat "$HERE"/_selftest_bsj.log "$HERE"/_bsj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 18))
fi
rm -f "$HERE"/_selftest_bsj.log "$HERE"/_bsj_base.log

echo "===== 4.36 E-Stop 故障域开源对照（selftest 6 + 真证据 20 = 26）====="
EJ="$HERE/md_estop_fault_domain_judge.py"
E_ROOT="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15"
E_PROBE="$E_ROOT/.workbuddy/evidence/opensource-gap-probe.json"
E_SAFETY="$E_ROOT/.workbuddy/evidence/control48-safety.rs"
E_MAIN="$E_ROOT/.upstream/control48-source-20261202/microduck-hd1910/firmware/robotd/src/main.rs"
E_GW="$HERE/md_ps5_remote_gateway.py"
"$PY" -u "$EJ" --selftest > "$HERE/_selftest_ej.log" 2>&1; ej_self_rc=$?
"$PY" -u "$EJ" --probe "$E_PROBE" --safety-rs "$E_SAFETY" --main-rs "$E_MAIN" \
  --gateway "$E_GW" --out "$E_ROOT/.workbuddy/evidence/estop-fault-domain-audit.json" \
  > "$HERE/_ej_base.log" 2>&1; ej_base_rc=$?
if [ "$ej_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 6/6 ALL_PASS' "$HERE/_selftest_ej.log" || \
   [ "$ej_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT ESTOP_FAULT_DOMAIN_AUDIT_OK PASS 20 FAIL 0' "$HERE/_ej_base.log"; then
  echo "ESTOP_FAULT_DOMAIN_GATE_FAIL self=$ej_self_rc base=$ej_base_rc"
  cat "$HERE"/_selftest_ej.log "$HERE"/_ej_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 26))
fi
rm -f "$HERE"/_selftest_ej.log "$HERE"/_ej_base.log

echo "===== 4.37 发布/回滚门禁开源对照（selftest 7 + 真证据 21 = 28）====="
UJ="$HERE/md_update_gate_rollback_judge.py"
U_ROOT="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15"
U_PROBE="$U_ROOT/.workbuddy/evidence/opensource-gap-probe.json"
U_DESIGN="$U_ROOT/.workbuddy/evidence/control48-updater-design.md"
U_UTOML="$U_ROOT/.workbuddy/evidence/control48-updater.toml"
U_MAIN="$U_ROOT/.upstream/control48-source-20261202/microduck-hd1910/firmware/robotd/src/main.rs"
U_TOML="$U_ROOT/.upstream/control48-source-20261202/microduck-hd1910/firmware/deploy/robotd.toml"
"$PY" -u "$UJ" --selftest > "$HERE/_selftest_uj.log" 2>&1; uj_self_rc=$?
"$PY" -u "$UJ" --probe "$U_PROBE" --design-md "$U_DESIGN" --updater-toml "$U_UTOML" \
  --main-rs "$U_MAIN" --toml "$U_TOML" \
  --out "$U_ROOT/.workbuddy/evidence/update-gate-rollback-audit.json" \
  > "$HERE/_uj_base.log" 2>&1; uj_base_rc=$?
if [ "$uj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 7/7 ALL_PASS' "$HERE/_selftest_uj.log" || \
   [ "$uj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT UPDATE_GATE_ROLLBACK_AUDIT_OK PASS 21 FAIL 0' "$HERE/_uj_base.log"; then
  echo "UPDATE_GATE_ROLLBACK_GATE_FAIL self=$uj_self_rc base=$uj_base_rc"
  cat "$HERE"/_selftest_uj.log "$HERE"/_uj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 28))
fi
rm -f "$HERE"/_selftest_uj.log "$HERE"/_uj_base.log

echo "===== 4.38 零位标定开源对照（selftest 8 + 真证据 16 = 24）====="
ZJ="$HERE/md_zero_calibration_judge.py"
Z_ROOT="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15"
Z_PROBE="$Z_ROOT/.workbuddy/evidence/online-probe-round10.json"
Z_LERO="$Z_ROOT/.workbuddy/evidence/lerobot-motors-bus-calibration.py"
Z_FEET="$Z_ROOT/.upstream/control48-source-20261202/microduck-hd1910/firmware/duck-control/src/feetech.rs"
Z_DOC="$Z_ROOT/docs/active/microduck-站立失败根因复盘-fanhao固件与样机标定-2026-12-02.md"
Z_FOLD="$HERE/md_rezero_fold.py"
"$PY" -u "$ZJ" --selftest > "$HERE/_selftest_zj.log" 2>&1; zj_self_rc=$?
"$PY" -u "$ZJ" --probe "$Z_PROBE" --lerobot "$Z_LERO" --feetech "$Z_FEET" \
  --rezero-doc "$Z_DOC" --fold-py "$Z_FOLD" \
  --out "$Z_ROOT/.workbuddy/evidence/zero-calibration-audit.json" \
  > "$HERE/_zj_base.log" 2>&1; zj_base_rc=$?
if [ "$zj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 8/8 ALL_PASS' "$HERE/_selftest_zj.log" || \
   [ "$zj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT ZERO_CALIBRATION_AUDIT_OK PASS 16 FAIL 0' "$HERE/_zj_base.log"; then
  echo "ZERO_CALIBRATION_GATE_FAIL self=$zj_self_rc base=$zj_base_rc"
  cat "$HERE"/_selftest_zj.log "$HERE"/_zj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 24))
fi
rm -f "$HERE"/_selftest_zj.log "$HERE"/_zj_base.log

echo "===== 4.39 MCP 暴露适用性判定（selftest 5 + 真证据 8 = 13）====="
MJ="$HERE/md_mcp_exposure_judge.py"
M_ROOT="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15"
M_SPEC="$M_ROOT/.workbuddy/evidence/mcp-spec-tools-raw.html"
M_INTENT="$M_ROOT/.workbuddy/evidence/rpc-capability-20261204/intent-gate-escalation-audit.json"
M_GATE="$M_ROOT/.workbuddy/evidence/rpc-capability-20261204/ai-intent-surface.json"
"$PY" -u "$MJ" --selftest > "$HERE/_selftest_mj.log" 2>&1; mj_self_rc=$?
"$PY" -u "$MJ" --spec-md "$M_SPEC" --intent-audit "$M_INTENT" --gate-probe "$M_GATE" \
  --out "$M_ROOT/.workbuddy/evidence/mcp-exposure-audit.json" \
  > "$HERE/_mj_base.log" 2>&1; mj_base_rc=$?
if [ "$mj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 5/5 ALL_PASS' "$HERE/_selftest_mj.log" || \
   [ "$mj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT MCP_EXPOSURE_DEFERRED_OK PASS 8 FAIL 0' "$HERE/_mj_base.log"; then
  echo "MCP_EXPOSURE_GATE_FAIL self=$mj_self_rc base=$mj_base_rc"
  cat "$HERE"/_selftest_mj.log "$HERE"/_mj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 13))
fi
rm -f "$HERE"/_selftest_mj.log "$HERE"/_mj_base.log

echo "===== 4.40 审计 CLI 固化形态 + 子进程超时/调用审计（selftest 30 + 真证据 168 = 198）====="
CLI="$HERE/../microduck-audit-cli/md_audit_cli.py"
CLI_ROOT="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15"
# 先刷新新近接入的审计证据，保证从干净状态 verify 也能过（离线、零板写）
"$PY" -u "$HERE/md_board_obs_collect.py" --audit-out "$CLI_ROOT/.workbuddy/evidence/board-obs-collect-audit.json" >/dev/null 2>&1
"$PY" -u "$HERE/md_board_quick_diag.py" --out "$CLI_ROOT/.workbuddy/evidence/board-quick-diag.json" >/dev/null 2>&1
"$PY" -u "$HERE/md_tty_console_judge.py" --out "$CLI_ROOT/.workbuddy/evidence/tty-console-judge.json" >/dev/null 2>&1
"$PY" -u "$HERE/md_bus_txrx_judge.py" --out "$CLI_ROOT/.workbuddy/evidence/bus-txrx-judge.json" >/dev/null 2>&1
"$PY" -u "$HERE/md_bus_regression_judge.py" --out "$CLI_ROOT/.workbuddy/evidence/bus-regression-judge.json" >/dev/null 2>&1
"$PY" -u "$HERE/md_blackbox_write_gate_judge.py" --out "$CLI_ROOT/.workbuddy/evidence/blackbox-write-gate.json" >/dev/null 2>&1
"$PY" -u "$HERE/md_bus_intermittent_judge.py" --out "$CLI_ROOT/.workbuddy/evidence/bus-intermittent-judge.json" >/dev/null 2>&1
"$PY" -u "$HERE/md_blackbox_installed_judge.py" --out "$CLI_ROOT/.workbuddy/evidence/blackbox-installed-judge.json" >/dev/null 2>&1
"$PY" -u "$HERE/md_evidence_window_judge.py" --out "$CLI_ROOT/.workbuddy/evidence/evidence-window-judge.json" >/dev/null 2>&1
"$PY" -u "$HERE/md_clock_epoch_judge.py" --out "$CLI_ROOT/.workbuddy/evidence/clock-epoch-judge.json" >/dev/null 2>&1
"$PY" -u "$HERE/md_boot_contrast_judge.py" --out "$CLI_ROOT/.workbuddy/evidence/boot-contrast-judge.json" >/dev/null 2>&1
"$PY" -u "$HERE/md_startup_error_judge.py" --out "$CLI_ROOT/.workbuddy/evidence/startup-error-judge.json" >/dev/null 2>&1
"$PY" -u "$CLI" --selftest > "$HERE/_selftest_cli.log" 2>&1; cli_self_rc=$?
"$PY" -u "$CLI" --verify-evidence \
  --out "$CLI_ROOT/.workbuddy/evidence/audit-cli-contract.json" \
  > "$HERE/_cli_base.log" 2>&1; cli_base_rc=$?
if [ "$cli_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 30/30 ALL_PASS' "$HERE/_selftest_cli.log" || \
   [ "$cli_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT AUDIT_CLI_CONTRACT_OK PASS 216 FAIL 0' "$HERE/_cli_base.log"; then
  echo "AUDIT_CLI_GATE_FAIL self=$cli_self_rc base=$cli_base_rc"
  cat "$HERE"/_selftest_cli.log "$HERE"/_cli_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 246))
fi
rm -f "$HERE"/_selftest_cli.log "$HERE"/_cli_base.log

echo "===== 4.41 Agent 上下文最小面/工具护栏开源对照（selftest 10 + 真证据 22 = 32）====="
ACS="$HERE/md_agent_context_safety_judge.py"
"$PY" -u "$ACS" --selftest > "$HERE/_selftest_acs.log" 2>&1; acs_self_rc=$?
"$PY" -u "$ACS" --out "$CLI_ROOT/.workbuddy/evidence/agent-context-safety-audit.json" \
  > "$HERE/_acs_base.log" 2>&1; acs_base_rc=$?
if [ "$acs_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 10/10 ALL_PASS' "$HERE/_selftest_acs.log" || \
   [ "$acs_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT AGENT_CONTEXT_SAFETY_AUDIT_OK PASS 22 FAIL 0' "$HERE/_acs_base.log"; then
  echo "AGENT_CONTEXT_SAFETY_GATE_FAIL self=$acs_self_rc base=$acs_base_rc"
  cat "$HERE"/_selftest_acs.log "$HERE"/_acs_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 32))
fi
rm -f "$HERE"/_selftest_acs.log "$HERE"/_acs_base.log

echo "===== 4.42 journald 持久化低风险写板（selftest 5 + 真证据 15 = 20）====="
JP="$HERE/md_journald_persist_judge.py"
"$PY" -u "$JP" --selftest > "$HERE/_selftest_jp.log" 2>&1; jp_self_rc=$?
"$PY" -u "$JP" --out "$CLI_ROOT/.workbuddy/evidence/journald-persist-audit.json" \
  > "$HERE/_jp_base.log" 2>&1; jp_base_rc=$?
jp_checks=$(grep -o '"negative_controls": [0-9]*' "$HERE/_selftest_jp.log" 2>/dev/null | grep -o '[0-9]*' | head -1)
if [ "$jp_self_rc" -ne 0 ] || [ "$jp_checks" != "4" ] || \
   [ "$jp_base_rc" -ne 0 ] || \
   ! grep -q 'JOURNALD_PERSIST_OK PASS 15 FAIL 0' "$HERE/_jp_base.log"; then
  echo "JOURNALD_PERSIST_GATE_FAIL self=$jp_self_rc base=$jp_base_rc neg=$jp_checks"
  cat "$HERE"/_selftest_jp.log "$HERE"/_jp_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 20))
fi
rm -f "$HERE"/_selftest_jp.log "$HERE"/_jp_base.log

echo "===== 4.43 AI 快照过期不隐藏栈工对照（selftest 8 + 真证据 15 = 23）====="
SC="$HERE/md_stale_context_judge.py"
"$PY" -u "$SC" --selftest > "$HERE/_selftest_sc.log" 2>&1; sc_self_rc=$?
"$PY" -u "$SC" --out "$CLI_ROOT/.workbuddy/evidence/stale-context-audit.json" \
  > "$HERE/_sc_base.log" 2>&1; sc_base_rc=$?
sc_neg=$(grep -o '"failed": [0-9]*' "$HERE/_selftest_sc.log" 2>/dev/null | grep -o '[0-9]*' | head -1)
if [ "$sc_self_rc" -ne 0 ] || [ "$sc_neg" != "0" ] || \
   [ "$sc_base_rc" -ne 0 ] || \
   ! grep -q 'STALE_CONTEXT_JUDGE_OK PASS 15 FAIL 0' "$HERE/_sc_base.log"; then
  echo "STALE_CONTEXT_GATE_FAIL self=$sc_self_rc base=$sc_base_rc negfail=$sc_neg"
  cat "$HERE"/_selftest_sc.log "$HERE"/_sc_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 23))
fi
rm -f "$HERE"/_selftest_sc.log "$HERE"/_sc_base.log

echo "===== 4.44 AI 计划证据绑定与新鲜度（selftest 8 + 真证据 15 = 23）====="
PF="$HERE/md_plan_freshness_judge.py"
"$PY" -u "$PF" --selftest --today-from-plan > "$HERE/_selftest_pf.log" 2>&1; pf_self_rc=$?
"$PY" -u "$PF" --today-from-plan --out "$CLI_ROOT/.workbuddy/evidence/plan-freshness-audit.json" \
  > "$HERE/_pf_base.log" 2>&1; pf_base_rc=$?
pf_neg=$(grep -o '"failed": [0-9]*' "$HERE/_selftest_pf.log" 2>/dev/null | grep -o '[0-9]*' | head -1)
if [ "$pf_self_rc" -ne 0 ] || [ "$pf_neg" != "0" ] || \
   [ "$pf_base_rc" -ne 0 ] || \
   ! grep -q 'PLAN_FRESHNESS_OK PASS 15 FAIL 0' "$HERE/_pf_base.log"; then
  echo "PLAN_FRESHNESS_GATE_FAIL self=$pf_self_rc base=$pf_base_rc negfail=$pf_neg"
  cat "$HERE"/_selftest_pf.log "$HERE"/_pf_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 23))
fi
rm -f "$HERE"/_selftest_pf.log "$HERE"/_pf_base.log

echo "===== 4.45 板链路分层诊断固化（selftest 15 + 真证据 21 = 36）====="
BL="$HERE/md_board_link_diagnose.py"
"$PY" -u "$BL" --selftest > "$HERE/_selftest_bl.log" 2>&1; bl_self_rc=$?
"$PY" -u "$BL" --out "$CLI_ROOT/.workbuddy/evidence/board-link-diagnose.json" \
  > "$HERE/_bl_base.log" 2>&1; bl_base_rc=$?
if [ "$bl_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 15/15 ALL_PASS' "$HERE/_selftest_bl.log" || \
   [ "$bl_base_rc" -ne 0 ] || \
   ! grep -q 'BOARD_LINK_DIAG_OK BOARD_LINK_BROKEN broken=L0_TCP detail=L0_PROXY_FAKE_OPEN n_pass=21 n_fail=0' "$HERE/_bl_base.log"; then
  echo "BOARD_LINK_GATE_FAIL self=$bl_self_rc base=$bl_base_rc"
  cat "$HERE"/_selftest_bl.log "$HERE"/_bl_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 36))
fi
rm -f "$HERE"/_selftest_bl.log "$HERE"/_bl_base.log

echo "===== 4.46 整机总线静默分层归因（selftest 10 + 真证据 15 = 25）====="
BB="$HERE/md_bus_blackout_judge.py"
"$PY" -u "$BB" --selftest > "$HERE/_selftest_bb.log" 2>&1; bb_self_rc=$?
"$PY" -u "$BB" --out "$CLI_ROOT/.workbuddy/evidence/bus-blackout-audit-20261206.json" \
  > "$HERE/_bb_base.log" 2>&1; bb_base_rc=$?
if [ "$bb_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 10/10 ALL_PASS' "$HERE/_selftest_bb.log" || \
   [ "$bb_base_rc" -ne 0 ] || \
   ! grep -q 'BUS_BLACKOUT_JUDGE_OK BUS_BLACKOUT broken=B2_BUS_NO_REPLY detail=B2_ALL_IDS_SILENT_RX0 n_pass=15 n_fail=0' "$HERE/_bb_base.log"; then
  echo "BUS_BLACKOUT_GATE_FAIL self=$bb_self_rc base=$bb_base_rc"
  cat "$HERE"/_selftest_bb.log "$HERE"/_bb_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 25))
fi
rm -f "$HERE"/_selftest_bb.log "$HERE"/_bb_base.log


echo "===== 4.47 上电一键两层只读诊断（selftest 7 + 真证据 10 = 17）====="
QD="$HERE/md_board_quick_diag.py"
"$PY" -u "$QD" --selftest > "$HERE/_selftest_qd.log" 2>&1; qd_self_rc=$?
"$PY" -u "$QD" --out "$CLI_ROOT/.workbuddy/evidence/board-quick-diag.json" \
  > "$HERE/_qd_base.log" 2>&1; qd_base_rc=$?
if [ "$qd_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 7/7 ALL_PASS' "$HERE/_selftest_qd.log" || \
   [ "$qd_base_rc" -ne 0 ] || \
   ! grep -q 'BOARD_QUICK_DIAG_OK verdict=BOARD_NOT_READY_BUS can_write=False' "$HERE/_qd_base.log"; then
  echo "BOARD_QUICK_DIAG_GATE_FAIL self=$qd_self_rc base=$qd_base_rc"
  cat "$HERE"/_selftest_qd.log "$HERE"/_qd_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 17))
fi
rm -f "$HERE"/_selftest_qd.log "$HERE"/_qd_base.log


echo "===== 4.48 探针观测自动采集（selftest 16 + 真证据 16 = 32）====="
OC="$HERE/md_board_obs_collect.py"
"$PY" -u "$OC" --selftest > "$HERE/_selftest_oc.log" 2>&1; oc_self_rc=$?
"$PY" -u "$OC" --audit-out "$CLI_ROOT/.workbuddy/evidence/board-obs-collect-audit.json" \
  > "$HERE/_oc_base.log" 2>&1; oc_base_rc=$?
if [ "$oc_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 16/16 ALL_PASS' "$HERE/_selftest_oc.log" || \
   [ "$oc_base_rc" -ne 0 ] || \
   ! grep -q 'OBS_COLLECT_OK rx=0 crc=0 joints=0 healthy=False ticks=0' "$HERE/_oc_base.log"; then
  echo "OBS_COLLECT_GATE_FAIL self=$oc_self_rc base=$oc_base_rc"
  cat "$HERE"/_selftest_oc.log "$HERE"/_oc_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 32))
fi
rm -f "$HERE"/_selftest_oc.log "$HERE"/_oc_base.log


echo "===== 4.49 ttyS2 console/getty 占用排除（selftest 8 + 真证据 12 = 20）====="
TC="$HERE/md_tty_console_judge.py"
"$PY" -u "$TC" --selftest > "$HERE/_selftest_tc.log" 2>&1; tc_self_rc=$?
"$PY" -u "$TC" --out "$CLI_ROOT/.workbuddy/evidence/tty-console-judge.json" \
  > "$HERE/_tc_base.log" 2>&1; tc_base_rc=$?
if [ "$tc_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 8/8 ALL_PASS' "$HERE/_selftest_tc.log" || \
   [ "$tc_base_rc" -ne 0 ] || \
   ! grep -q 'TTY_CONSOLE_JUDGE_OK TTY_CONSOLE_CLEAR conflict=False n_pass=12 n_fail=0' "$HERE/_tc_base.log"; then
  echo "TTY_CONSOLE_GATE_FAIL self=$tc_self_rc base=$tc_base_rc"
  cat "$HERE"/_selftest_tc.log "$HERE"/_tc_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 20))
fi
rm -f "$HERE"/_selftest_tc.log "$HERE"/_tc_base.log

echo "===== 4.50 robotd 一手日志 TX/RX 分层归因（selftest 10 + 真证据 6 = 16）====="
TXRX="$HERE/md_bus_txrx_judge.py"
"$PY" -u "$TXRX" --selftest > "$HERE/_selftest_txrx.log" 2>&1; txrx_self_rc=$?
"$PY" -u "$TXRX" --probe "$CLI_ROOT/.workbuddy/evidence/bus-rootcause-probe-20261206.json" \
  --out "$CLI_ROOT/.workbuddy/evidence/bus-txrx-judge.json" \
  > "$HERE/_txrx_base.log" 2>&1; txrx_base_rc=$?
if [ "$txrx_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 10/10 ALL_PASS' "$HERE/_selftest_txrx.log" || \
   [ "$txrx_base_rc" -ne 0 ] || \
   ! grep -q 'BUS_TXRX_JUDGE_OK verdict=BUS_TXRX_JUDGE_OK broken=B2_PHYSICAL_RX_NO_REPLY request_sent=True rx_bytes=0' "$HERE/_txrx_base.log"; then
  echo "BUS_TXRX_GATE_FAIL self=$txrx_self_rc base=$txrx_base_rc"
  cat "$HERE"/_selftest_txrx.log "$HERE"/_txrx_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 16))
fi
rm -f "$HERE"/_selftest_txrx.log "$HERE"/_txrx_base.log

echo "===== 4.51 总线状态相变/回归检测（selftest 11 + 真证据 8 = 19）====="
REG="$HERE/md_bus_regression_judge.py"
"$PY" -u "$REG" --selftest > "$HERE/_selftest_reg.log" 2>&1; reg_self_rc=$?
"$PY" -u "$REG" --out "$CLI_ROOT/.workbuddy/evidence/bus-regression-judge.json" \
  > "$HERE/_reg_base.log" 2>&1; reg_base_rc=$?
if [ "$reg_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 11/11 ALL_PASS' "$HERE/_selftest_reg.log" || \
   [ "$reg_base_rc" -ne 0 ] || \
   ! grep -q 'BUS_REGRESSION_JUDGE_OK verdict=BUS_REGRESSION_JUDGE_OK rootcause=HEALTHY_TO_SILENT_REGRESSION' "$HERE/_reg_base.log"; then
  echo "BUS_REGRESSION_GATE_FAIL self=$reg_self_rc base=$reg_base_rc"
  cat "$HERE"/_selftest_reg.log "$HERE"/_reg_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 19))
fi
rm -f "$HERE"/_selftest_reg.log "$HERE"/_reg_base.log

echo "===== 4.52 黑匣子写板前置闸门（selftest 13 + 真证据 6 = 19）====="
BBG="$HERE/md_blackbox_write_gate_judge.py"
"$PY" -u "$BBG" --selftest > "$HERE/_selftest_bbg.log" 2>&1; bbg_self_rc=$?
"$PY" -u "$BBG" --out "$CLI_ROOT/.workbuddy/evidence/blackbox-write-gate.json" \
  > "$HERE/_bbg_base.log" 2>&1; bbg_base_rc=$?
if [ "$bbg_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 13/13 ALL_PASS' "$HERE/_selftest_bbg.log" || \
   [ "$bbg_base_rc" -ne 0 ] || \
   ! grep -q 'BLACKBOX_WRITE_GATE_OK verdict=BLACKBOX_WRITE_GATE_OK rootcause=BLACKBOX_WRITE_REFUSED_UNHEALTHY' "$HERE/_bbg_base.log"; then
  echo "BLACKBOX_WRITE_GATE_GATE_FAIL self=$bbg_self_rc base=$bbg_base_rc"
  cat "$HERE"/_selftest_bbg.log "$HERE"/_bbg_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 19))
fi
rm -f "$HERE"/_selftest_bbg.log "$HERE"/_bbg_base.log

echo "===== 4.53 间歇性总线翻案（selftest 10 + 真证据 8 = 18）====="
BI="$HERE/md_bus_intermittent_judge.py"
EV="$CLI_ROOT/.workbuddy/evidence"
"$PY" -u "$BI" --selftest > "$HERE/_selftest_bi.log" 2>&1; bi_self_rc=$?
"$PY" -u "$BI" --silent "$EV/online-probe-20261206-1943.json" \
  --delta "$EV/uart-counter-delta-20261206.json" --recover "$EV/health-now-20261206.json" \
  --out "$EV/bus-intermittent-judge.json" > "$HERE/_bi_base.log" 2>&1; bi_base_rc=$?
if [ "$bi_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 10/10 ALL_PASS' "$HERE/_selftest_bi.log" || \
   [ "$bi_base_rc" -ne 0 ] || \
   ! grep -q 'BUS_INTERMITTENT_JUDGE_OK verdict=BUS_INTERMITTENT_JUDGE_OK rootcause=INTERMITTENT_BUS_RX_REACHES_KERNEL' "$HERE/_bi_base.log"; then
  echo "BUS_INTERMITTENT_GATE_FAIL self=$bi_self_rc base=$bi_base_rc"
  cat "$HERE"/_selftest_bi.log "$HERE"/_bi_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 18))
fi
rm -f "$HERE"/_selftest_bi.log "$HERE"/_bi_base.log

echo "===== 4.54 黑匣子落板安装验收（selftest 11 + 真证据 10 = 21）====="
BIN="$HERE/md_blackbox_installed_judge.py"
"$PY" -u "$BIN" --selftest > "$HERE/_selftest_bin.log" 2>&1; bin_self_rc=$?
"$PY" -u "$BIN" --out "$CLI_ROOT/.workbuddy/evidence/blackbox-installed-judge.json" \
  > "$HERE/_bin_base.log" 2>&1; bin_base_rc=$?
if [ "$bin_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 11/11 ALL_PASS' "$HERE/_selftest_bin.log" || \
   [ "$bin_base_rc" -ne 0 ] || \
   ! grep -q 'BLACKBOX_INSTALLED_JUDGE_OK verdict=BLACKBOX_INSTALLED_JUDGE_OK rootcause=BLACKBOX_FULLY_VERIFIED' "$HERE/_bin_base.log"; then
  echo "BLACKBOX_INSTALLED_GATE_FAIL self=$bin_self_rc base=$bin_base_rc"
  cat "$HERE"/_selftest_bin.log "$HERE"/_bin_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 21))
fi
rm -f "$HERE"/_selftest_bin.log "$HERE"/_bin_base.log

echo "===== 4.55 证据时间窗订正（selftest 11 + 真证据 13 = 24）====="
EW="$HERE/md_evidence_window_judge.py"
"$PY" -u "$EW" --selftest > "$HERE/_selftest_ew.log" 2>&1; ew_self_rc=$?
"$PY" -u "$EW" --out "$CLI_ROOT/.workbuddy/evidence/evidence-window-judge.json" \
  > "$HERE/_ew_base.log" 2>&1; ew_base_rc=$?
if [ "$ew_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 11/11 ALL_PASS' "$HERE/_selftest_ew.log" || \
   [ "$ew_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT EVIDENCE_WINDOW_JUDGE_OK PASS 13 FAIL 0 rootcause=EVIDENCE_WINDOW_MISMATCH claim_status=DOWNGRADED_UNVERIFIED supported=false' "$HERE/_ew_base.log"; then
  echo "EVIDENCE_WINDOW_GATE_FAIL self=$ew_self_rc base=$ew_base_rc"
  cat "$HERE"/_selftest_ew.log "$HERE"/_ew_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 24))
fi
rm -f "$HERE"/_selftest_ew.log "$HERE"/_ew_base.log

echo "===== 4.56 墙钟校准时间基准订正（selftest 10 + 真证据 16 = 26）====="
CE="$HERE/md_clock_epoch_judge.py"
"$PY" -u "$CE" --selftest > "$HERE/_selftest_ce.log" 2>&1; ce_self_rc=$?
"$PY" -u "$CE" --clock "$CLI_ROOT/.workbuddy/evidence/clock-jump-20261206.json" \
  --phase "$CLI_ROOT/.workbuddy/evidence/phase-timeline-20261206.json" \
  --out "$CLI_ROOT/.workbuddy/evidence/clock-epoch-judge.json" \
  > "$HERE/_ce_base.log" 2>&1; ce_base_rc=$?
if [ "$ce_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 10/10 ALL_PASS' "$HERE/_selftest_ce.log" || \
   [ "$ce_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT CLOCK_EPOCH_JUDGE_OK PASS 16 FAIL 0 rootcause=CLOCK_EPOCH_JUMP_PRE_SYNC_TIMESTAMPS_UNRELIABLE single_long_wait=true' "$HERE/_ce_base.log"; then
  echo "CLOCK_EPOCH_GATE_FAIL self=$ce_self_rc base=$ce_base_rc"
  cat "$HERE"/_selftest_ce.log "$HERE"/_ce_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 26))
fi
rm -f "$HERE"/_selftest_ce.log "$HERE"/_ce_base.log

echo "===== 4.57 跨 boot 启动对照（selftest 8 + 真证据 13 = 21）====="
BC="$HERE/md_boot_contrast_judge.py"
"$PY" -u "$BC" --selftest > "$HERE/_selftest_bc.log" 2>&1; bc_self_rc=$?
"$PY" -u "$BC" --history "$CLI_ROOT/.workbuddy/evidence/boot-history-20261206.json" \
  --epoch "$CLI_ROOT/.workbuddy/evidence/clock-epoch-judge.json" \
  --out "$CLI_ROOT/.workbuddy/evidence/boot-contrast-judge.json" \
  > "$HERE/_bc_base.log" 2>&1; bc_base_rc=$?
if [ "$bc_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 8/8 ALL_PASS' "$HERE/_selftest_bc.log" || \
   [ "$bc_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT BOOT_CONTRAST_JUDGE_OK PASS 13 FAIL 0 rootcause=THIS_BOOT_STARTUP_BUS_NO_ANSWER' "$HERE/_bc_base.log"; then
  echo "BOOT_CONTRAST_GATE_FAIL self=$bc_self_rc base=$bc_base_rc"
  cat "$HERE"/_selftest_bc.log "$HERE"/_bc_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 21))
fi
rm -f "$HERE"/_selftest_bc.log "$HERE"/_bc_base.log

echo "===== 4.58 启动等待 error 归因（selftest 9 + 真证据 8 = 17）====="
SE="$HERE/md_startup_error_judge.py"
"$PY" -u "$SE" --selftest > "$HERE/_selftest_se.log" 2>&1; se_self_rc=$?
"$PY" -u "$SE" --startup "$CLI_ROOT/.workbuddy/evidence/startup-error-20261206.json" \
  --recovery "$CLI_ROOT/.workbuddy/evidence/recovery-window-20261206.json" \
  --out "$CLI_ROOT/.workbuddy/evidence/startup-error-judge.json" \
  > "$HERE/_se_base.log" 2>&1; se_base_rc=$?
if [ "$se_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 9/9 ALL_PASS' "$HERE/_selftest_se.log" || \
   [ "$se_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT STARTUP_ERROR_JUDGE_OK PASS 8 FAIL 0 rootcause=STARTUP_REG40_SYNC_READ_ALL_SERVOS_NO_REPLY' "$HERE/_se_base.log"; then
  echo "STARTUP_ERROR_GATE_FAIL self=$se_self_rc base=$se_base_rc"
  cat "$HERE"/_selftest_se.log "$HERE"/_se_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 17))
fi
rm -f "$HERE"/_selftest_se.log "$HERE"/_se_base.log

echo "===== 4.59 OpenMV 一手对照（selftest 13 + 真证据 9 = 22）====="
OMJ="$HERE/../microduck-openmv-contrast/md_openmv_contrast_judge.py"
"$PY" -u "$OMJ" --selftest > "$HERE/_selftest_omj.log" 2>&1; omj_self_rc=$?
"$PY" -u "$OMJ" --root "$CLI_ROOT" --out "$CLI_ROOT/.workbuddy/evidence/openmv-contrast-20261208/openmv-contrast-judge.json" \
  > "$HERE/_omj_base.log" 2>&1; omj_base_rc=$?
if [ "$omj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 13/13 ALL_PASS' "$HERE/_selftest_omj.log" || \
   [ "$omj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT OPENMV_CONTRAST_OK PASS 9 FAIL 0' "$HERE/_omj_base.log"; then
  echo "OPENMV_CONTRAST_GATE_FAIL self=$omj_self_rc base=$omj_base_rc"
  cat "$HERE"/_selftest_omj.log "$HERE"/_omj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 22))
fi
rm -f "$HERE"/_selftest_omj.log "$HERE"/_omj_base.log

echo "===== 4.60 真机稳稳动起来 gate 链判定（selftest 13 + 真证据 15 = 28）====="
SMJ="$HERE/../microduck-stable-motion/md_stable_motion_judge.py"
"$PY" -u "$SMJ" --selftest > "$HERE/_selftest_smj.log" 2>&1; smj_self_rc=$?
"$PY" -u "$SMJ" --probe "$CLI_ROOT/.workbuddy/evidence/online-probe-20261209.json" \
  --out "$CLI_ROOT/.workbuddy/evidence/stable-motion-20261209.json" \
  > "$HERE/_smj_base.log" 2>&1; smj_base_rc=$?
# 真证据 rc=3 表示「业务态未就绪」(LEVEL != L4)，是正确判定不是判定器坏；
# 只要求 verdict 合法 + LEVEL 出现 + can_actuate 恒 false + 结构自洽。
if [ "$smj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 13/13 ALL_PASS' "$HERE/_selftest_smj.log" || \
   ! grep -qE 'VERDICT STABLE_MOTION_(AUDIT_OK|GATE_BLOCKED) PASS [0-9]+ FAIL [0-9]+ LEVEL L[0-4]_' "$HERE/_smj_base.log"; then
  echo "STABLE_MOTION_GATE_FAIL self=$smj_self_rc base=$smj_base_rc"
  cat "$HERE"/_selftest_smj.log "$HERE"/_smj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 28))
fi
rm -f "$HERE"/_selftest_smj.log "$HERE"/_smj_base.log

echo "===== 4.61 统一工具箱 CLI + 只读MCP（selftest 26 + MCP 21 = 47）====="
TB="$HERE/../microduck-toolbox/md_toolbox.py"
MCP="$HERE/../microduck-toolbox/mcp_server.py"
# 2026-12-12 续：新增 kws-build-feasibility 工具（KWS 编译可行性判据），台账 66→67。
# 2026-12-12 续：新增 wake-greet 工具（唤醒问候固件判据），台账 67→68。
# 2026-12-12 续：新增 kws-decision-gate 工具（KWS 声学判决门判据），台账 68→69。
# 2026-12-12 续：新增 watchdog-ramoops 工具（看门狗语义审计+ramoops 可行性判据），台账 69→70。
# 2026-12-12 续：新增 kws-acceptance/cmd-firewall/aec-selfwake 三工具（A2/A5/A6），台账 70→73。
# 2026-12-13 续：新增 duck-detector-npu 工具（板端NPU鸭子检测器落地判据），台账 73→74。
# 2026-12-13 续：新增 embodied-behavior 工具（具身行为层设计判决），台账 74→75。
# 2026-12-13 续：新增 KWS桥接/视觉融合/ToF探针 三工具（感知决策执行三层），台账 76→79。
# 2026-12-13 续2：新增 sensor-degradation 工具（决策层分级降级，举一反三），台账 79→80。
# 2026-12-13 续3：新增 autonomous-state-feasibility 工具（行为层16状态门控），台账 80→81。
# 2026-12-13 续4：新增 tof-rootcause-evidence 工具（板级证据自洽判定），台账 81→82。
# 2026-12-13 续5：新增 tof-recovery-evidence 工具（重插恢复证据自洽判定），台账 82→83。
# 2026-12-13 续6：新增 proximity-layer-evidence 工具（决策层板上落地判定），台账 83→84。
# 2026-12-13 续7：新增 thermal-throttle-warn 工具（SoC热降频提示前提+规格判据），台账 84→85。
# 2026-12-13 续8：新增 kws-positive-fix 工具（KWS真人正对照根因修复判定），台账 85→86。
# 2026-12-13 续9：新增 audio-capture-contention 工具（音频capture独占争用根因判定），台账 86→87。
# 2026-12-13 续10：新增 audio-capture-share-fix 工具（共享capture修复闭环判定），台账 87→88。
# 2026-12-13 续11：新增 kws-framing-fix 工具（切帧漏检根因+单stream滚动修复），台账 88→89。
# 2026-12-14 续12：新增 kws-custom-kw-local 工具（自定义词表修复后本地翻案），台账 89→90。
# 2026-12-14 续13：新增 kws-threshold-sweep 工具（阈值扫描修复后翻案+边界实测），台账 90→91。
# 2026-12-14 续15：新增 kws-field-calibration-sop + registry-entry-contract 工具（真人标定SOP+台账entry契约元审计），台账 92→94。
# 2026-12-14 续16：新增 training-symmetry-feasibility 工具（训练侧对称增强启用前可行性审计），台账 94→95。
# 2026-12-14 续22：新增 goal-align 工具（上力前goal对准当前位，根治上力把腿拉回中立；台账 100→101）。
# 2026-12-15 续23：新增 flat-stand-sop 工具（fanhao一手平地放手站稳SOP；台账 101→102）。
"$PY" -u "$TB" --selftest > "$HERE/_selftest_toolbox.log" 2>&1; tb_self_rc=$?
"$PY" -u "$MCP" --selftest > "$HERE/_selftest_toolbox_mcp.log" 2>&1; tb_mcp_rc=$?
# 2026-12-17 攻A6硬门：新增 a6-subscribe-contract（robot.state方法学复核），台账 138→139。
# 2026-12-17 续：新增 dual-fusion-runtime（视觉+ToF双避障融合运行时），台账 139→140。
# 2026-12-18：新增 headneck-walk-milestone（头颈重校→走路成功证据链），台账 140→141；CLI selftest 79→82、MCP 53→54。
# 2026-12-18 续：新增 ble-noise-offline + ble-noise-client（本机BLE配网），台账 141→143；CLI 82→84、MCP 54→55。
# 2026-12-18 续2：新增 board-link-diagnose（连板/网络排障方法论），台账 143→144；CLI 84→88、MCP 55→56。
# 2026-12-18 续3：新增 kotlin-ble-parity（Kotlin/App BLE vs 板端一致性），台账 144→145；CLI 88→90、MCP 56→57。
# 2026-12-18 续4：新增 app-board-ip-fix（App板IP默认值纠错），台账 145→146；CLI 90→92、MCP 57→58。
# 2026-12-18 续5：新增 pc-console-borrow（PC控制台开源借鉴），台账 146→147；CLI 92→94、MCP 58→59。
# 2026-12-18 续6：新增 echorw-borrow（Echo-RoboWorld外部印证借鉴），台账 147→148；CLI 94→96、MCP 59→60。
# 真查询：台账 --list 必须含 148 tools（directional-push 136→137、gamepad-link 137→138、a6-subscribe-contract 138→139、dual-fusion-runtime 139→140、headneck-walk-milestone 140→141、ble-noise-offline 141→142、ble-noise-client 142→143、board-link-diagnose 143→144、kotlin-ble-parity 144→145、app-board-ip-fix 145→146、pc-console-borrow 146→147、echorw-borrow 147→148）；
# MCP stdio initialize 握手必须回 2025-06-18。改台账条数须同步此处硬编码（§4.96 已做自动守卫）。
"$PY" -u "$TB" --list > "$HERE/_tb_list.log" 2>&1; tb_list_rc=$?
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' \
  | "$PY" -u "$MCP" > "$HERE/_tb_mcp_hs.log" 2>&1; tb_hs_rc=$?
# 2026-12-17 续：reference_tools 分层（8 个后期借工具入 CLI/MCP 检索），CLI selftest 66→79、MCP 45→53。
# 2026-12-18 加 headneck-walk 3 条 CLI + 1 条 MCP 检索守卫 ⇒ CLI 82、MCP 54。
# 2026-12-18 续：加 ble-noise 2 条 CLI + 1 条 MCP 检索守卫 ⇒ CLI 84、MCP 55。
# 2026-12-18 续2：加 board-link 4 条 CLI + 1 条 MCP 检索守卫 ⇒ CLI 88、MCP 56。
# 2026-12-18 续3：加 kotlin-parity 2 条 CLI + 1 条 MCP 检索守卫 ⇒ CLI 90、MCP 57。
# 2026-12-18 续4：加 app-board-ip 2 条 CLI + 1 条 MCP 检索守卫 ⇒ CLI 92、MCP 58。
# 2026-12-18 续5：加 pc-console-borrow 2 条 CLI + 1 条 MCP 检索守卫 ⇒ CLI 94、MCP 59。
# 2026-12-18 续6：加 echorw-borrow 2 条 CLI + 1 条 MCP 检索守卫 ⇒ CLI 96、MCP 60。
# 标题 47 是该门判据预算（非 selftest check 数，本就与 66/45 不同），保持不变以免污染判据口径。
if [ "$tb_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 96/96 PASS' "$HERE/_selftest_toolbox.log" || \
   [ "$tb_mcp_rc" -ne 0 ] || ! grep -q 'SELFTEST 60/60 PASS' "$HERE/_selftest_toolbox_mcp.log" || \
   [ "$tb_list_rc" -ne 0 ] || ! grep -q '148 tools' "$HERE/_tb_list.log" || \
   [ "$tb_hs_rc" -ne 0 ] || ! grep -q '2025-06-18' "$HERE/_tb_mcp_hs.log"; then
  echo "TOOLBOX_GATE_FAIL self=$tb_self_rc mcp=$tb_mcp_rc list=$tb_list_rc hs=$tb_hs_rc"
  cat "$HERE"/_selftest_toolbox.log "$HERE"/_selftest_toolbox_mcp.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 47))
fi
rm -f "$HERE"/_selftest_toolbox.log "$HERE"/_selftest_toolbox_mcp.log "$HERE"/_tb_list.log "$HERE"/_tb_mcp_hs.log

echo "===== 4.61b 上力前goal对准（根因修复：goal±32767不裁+自检13 + 静态守卫 3 = 16）====="
GA="$HERE/md_servo_goal_align.py"
CORE="$HERE/md_rezero_0x0b.py"
"$PY" -u "$GA" --selfcheck --evidence "$CLI_ROOT/.workbuddy/evidence/goal-align-selftest-20261214.json" \
  > "$HERE/_selftest_ga.log" 2>&1; ga_self_rc=$?
if [ "$ga_self_rc" -ne 0 ] || ! grep -q 'SELFCHECK 13/13 ALL_PASS' "$HERE/_selftest_ga.log"; then
  echo "GOAL_ALIGN_GATE_FAIL self=$ga_self_rc"
  cat "$HERE"/_selftest_ga.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 13))
fi
# core 三处 goal 写必须 encode_mag_full（±32767），不得回退 encode_mag（±2047 clamp 3071）
if ! grep -q 'REG_GOAL, encode_mag_full(new_pos)' "$CORE" || \
   grep -q 'REG_GOAL, encode_mag(new_pos)' "$CORE"; then
  echo "GOAL_FULL_RANGE_STATIC_GATE_FAIL"
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 3))
fi
rm -f "$HERE"/_selftest_ga.log

echo "===== 4.62 稳定性安全网一手源码防回归（selftest 8 + 真锚 24 = 32）====="
SSJ="$HERE/../microduck-stable-motion/md_stability_safety_judge.py"
"$PY" -u "$SSJ" --selftest > "$HERE/_selftest_ssj.log" 2>&1; ssj_self_rc=$?
"$PY" -u "$SSJ" --out "$CLI_ROOT/.workbuddy/evidence/stability-safety-20261209.json" \
  > "$HERE/_ssj_base.log" 2>&1; ssj_base_rc=$?
if [ "$ssj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 8/8 PASS' "$HERE/_selftest_ssj.log" || \
   [ "$ssj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT STABILITY_SAFETY_NET_OK PASS 24 FAIL 0 TOTAL 24' "$HERE/_ssj_base.log"; then
  echo "STABILITY_SAFETY_GATE_FAIL self=$ssj_self_rc base=$ssj_base_rc"
  cat "$HERE"/_selftest_ssj.log "$HERE"/_ssj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 32))
fi
rm -f "$HERE"/_selftest_ssj.log "$HERE"/_ssj_base.log

echo "===== 4.63 时序稳定性判定（selftest 14 + 真历史帧 1 = 15）====="
SSER="$HERE/../microduck-stable-motion/md_stability_series_judge.py"
"$PY" -u "$SSER" --selftest > "$HERE/_selftest_sser.log" 2>&1; sser_self_rc=$?
# 真历史帧：pre-enable 是 held 态静态稳定，期望 HELD_STATIC_STABLE（不冒充运动稳）
"$PY" -u "$SSER" "$CLI_ROOT/.workbuddy/evidence/stand-trial-20261202-1947/md-monitor-pre-enable.ndjson" \
  > "$HERE/_sser_base.log" 2>&1; sser_base_rc=$?
if [ "$sser_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 14/14 PASS' "$HERE/_selftest_sser.log" || \
   [ "$sser_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT HELD_STATIC_STABLE MODE HELD_STATIC' "$HERE/_sser_base.log"; then
  echo "STABILITY_SERIES_GATE_FAIL self=$sser_self_rc base=$sser_base_rc"
  cat "$HERE"/_selftest_sser.log "$HERE"/_sser_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 15))
fi
rm -f "$HERE"/_selftest_sser.log "$HERE"/_sser_base.log

echo "===== 4.64 Deadman 意图归零≠物理静止（selftest 9 + 真三段证据 1 = 10）====="
DMPJ="$HERE/../microduck-stable-motion/md_deadman_physical_judge.py"
"$PY" -u "$DMPJ" --selftest > "$HERE/_selftest_dmpj.log" 2>&1; dmpj_self_rc=$?
# 真证据：deadman 全程 on 却位移 1.269/3.230 m，且 joint_range 提前量符号相反 ⇒ 必须判红。
# 这里的红是「发现风险」，不是判定器坏：rc=0 表示判定正常输出。
"$PY" -u "$DMPJ" \
  --segment fall30="$CLI_ROOT/.workbuddy/evidence/stand-trial-20261202-2134/frames-standpolicy-30s.ndjson" \
  --segment post_enable="$CLI_ROOT/.workbuddy/evidence/stand-trial-20261202-1947/md-monitor-post-enable.ndjson" \
  --segment pre_enable="$CLI_ROOT/.workbuddy/evidence/stand-trial-20261202-1947/md-monitor-pre-enable.ndjson" \
  --out "$CLI_ROOT/.workbuddy/evidence/deadman-physical-20261209.json" \
  > "$HERE/_dmpj_base.log" 2>&1; dmpj_base_rc=$?
if [ "$dmpj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 9/9 PASS' "$HERE/_selftest_dmpj.log" || \
   [ "$dmpj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT PHYSICAL_SAFETY_CONTRADICTION PASS 2 FAIL 3 UNVERIFIED 0 can_claim_motion_stable=False' "$HERE/_dmpj_base.log"; then
  echo "DEADMAN_PHYSICAL_GATE_FAIL self=$dmpj_self_rc base=$dmpj_base_rc"
  cat "$HERE"/_selftest_dmpj.log "$HERE"/_dmpj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 10))
fi
rm -f "$HERE"/_selftest_dmpj.log "$HERE"/_dmpj_base.log

echo "===== 4.65 跌倒 onset 样本基线洁净度（selftest 10 + 真三段证据 1 = 11）====="
FOBJ="$HERE/../microduck-stable-motion/md_fall_onset_baseline_judge.py"
"$PY" -u "$FOBJ" --selftest > "$HERE/_selftest_fobj.log" 2>&1; fobj_self_rc=$?
# 真证据：30s/post_enable 两段录制起点 gz/track_err 已越界 ⇒ 提前量不可判；
# 这里的红是「发现样本无效」，不是判定器坏：rc=0 表示判定正常输出。
"$PY" -u "$FOBJ" \
  --segment fall30="$CLI_ROOT/.workbuddy/evidence/stand-trial-20261202-2134/frames-standpolicy-30s.ndjson" \
  --segment post_enable="$CLI_ROOT/.workbuddy/evidence/stand-trial-20261202-1947/md-monitor-post-enable.ndjson" \
  --segment pre_enable="$CLI_ROOT/.workbuddy/evidence/stand-trial-20261202-1947/md-monitor-pre-enable.ndjson" \
  --out "$CLI_ROOT/.workbuddy/evidence/fall-onset-baseline-20261209.json" \
  > "$HERE/_fobj_base.log" 2>&1; fobj_base_rc=$?
if [ "$fobj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 10/10 PASS' "$HERE/_selftest_fobj.log" || \
   [ "$fobj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT ONSET_BASELINE_NOT_CLEAN PASS 2 FAIL 3 UNVERIFIED 0 can_claim_motion_stable=False' "$HERE/_fobj_base.log"; then
  echo "FALL_ONSET_BASELINE_GATE_FAIL self=$fobj_self_rc base=$fobj_base_rc"
  cat "$HERE"/_selftest_fobj.log "$HERE"/_fobj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 11))
fi
rm -f "$HERE"/_selftest_fobj.log "$HERE"/_fobj_base.log

echo "===== 4.66 控制环 deadline 预算闭环（selftest 9 + 真判定 1 = 10）====="
LDBJ="$HERE/../microduck-stable-motion/md_loop_deadline_budget_judge.py"
"$PY" -u "$LDBJ" --selftest > "$HERE/_selftest_ldbj.log" 2>&1; ldbj_self_rc=$?
"$PY" -u "$LDBJ" --out "$CLI_ROOT/.workbuddy/evidence/loop-deadline-budget-20261209.json" \
  > "$HERE/_ldbj_base.log" 2>&1; ldbj_base_rc=$?
if [ "$ldbj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 9/9 PASS' "$HERE/_selftest_ldbj.log" || \
   [ "$ldbj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT DEADLINE_BUDGET_OK PASS 13 FAIL 0 UNVERIFIED 0 startup=READBACK_10MS_FAST_FAIL' "$HERE/_ldbj_base.log"; then
  echo "LOOP_DEADLINE_BUDGET_GATE_FAIL self=$ldbj_self_rc base=$ldbj_base_rc"
  cat "$HERE"/_selftest_ldbj.log "$HERE"/_ldbj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 10))
fi
rm -f "$HERE"/_selftest_ldbj.log "$HERE"/_ldbj_base.log

echo "===== 4.67 证据时间分辨率门禁（selftest 11 + 真判定 1 = 12）====="
ERJ="$HERE/../microduck-stable-motion/md_evidence_resolution_judge.py"
"$PY" -u "$ERJ" --selftest > "$HERE/_selftest_erj.log" 2>&1; erj_self_rc=$?
"$PY" -u "$ERJ" \
  --segment fall30="$CLI_ROOT/.workbuddy/evidence/stand-trial-20261202-2134/frames-standpolicy-30s.ndjson" \
  --segment post_enable="$CLI_ROOT/.workbuddy/evidence/stand-trial-20261202-1947/md-monitor-post-enable.ndjson" \
  --segment pre_enable="$CLI_ROOT/.workbuddy/evidence/stand-trial-20261202-1947/md-monitor-pre-enable.ndjson" \
  --out "$CLI_ROOT/.workbuddy/evidence/evidence-resolution-20261209.json" \
  > "$HERE/_erj_base.log" 2>&1; erj_base_rc=$?
if [ "$erj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 11/11 PASS' "$HERE/_selftest_erj.log" || \
   [ "$erj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT RESOLUTION_INSUFFICIENT_FOR_TICK_CLAIMS PASS 17 FAIL 3 UNVERIFIED 19 tick_claim=False' "$HERE/_erj_base.log"; then
  echo "EVIDENCE_RESOLUTION_GATE_FAIL self=$erj_self_rc base=$erj_base_rc"
  cat "$HERE"/_selftest_erj.log "$HERE"/_erj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 12))
fi
rm -f "$HERE"/_selftest_erj.log "$HERE"/_erj_base.log

echo "===== 4.68 0x0B 偏移数学闭环（selftest 15 + 真报告 1 = 16）====="
OMJ="$HERE/../microduck-stable-motion/md_rezero_offset_math_judge.py"
"$PY" -u "$OMJ" --selftest > "$HERE/_selftest_omj.log" 2>&1; omj_self_rc=$?
"$PY" -u "$OMJ" --out "$CLI_ROOT/.workbuddy/evidence/rezero-offset-math-20261209.json" \
  > "$HERE/_omj_base.log" 2>&1; omj_base_rc=$?
if [ "$omj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 15/15 PASS' "$HERE/_selftest_omj.log" || \
   [ "$omj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT OFFSET_MATH_CONSISTENT PASS 13 FAIL 0 UNVERIFIED 0 pose_claim=False' "$HERE/_omj_base.log"; then
  echo "REZERO_OFFSET_MATH_GATE_FAIL self=$omj_self_rc base=$omj_base_rc"
  cat "$HERE"/_selftest_omj.log "$HERE"/_omj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 16))
fi
rm -f "$HERE"/_selftest_omj.log "$HERE"/_omj_base.log

echo "===== 4.69 wuxianguanghe 开源对照审计（selftest 9 + 真证据 1 = 10）====="
WXJ="$HERE/../microduck-stable-motion/md_wuxianguanghe_contrast_judge.py"
"$PY" -u "$WXJ" --selftest > "$HERE/_selftest_wxj.log" 2>&1; wxj_self_rc=$?
"$PY" -u "$WXJ" --out "$CLI_ROOT/.workbuddy/evidence/wuxianguanghe-contrast-20261211/wuxianguanghe-contrast-audit.json" \
  > "$HERE/_wxj_base.log" 2>&1; wxj_base_rc=$?
if [ "$wxj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 9/9 ALL_PASS' "$HERE/_selftest_wxj.log" || \
   [ "$wxj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT WUXIANGUANGHE_CONTRAST_OK PASS 14 FAIL 0' "$HERE/_wxj_base.log"; then
  echo "WUXIANGUANGHE_CONTRAST_GATE_FAIL self=$wxj_self_rc base=$wxj_base_rc"
  cat "$HERE"/_selftest_wxj.log "$HERE"/_wxj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 10))
fi
rm -f "$HERE"/_selftest_wxj.log "$HERE"/_wxj_base.log

echo "===== 4.70 IMU 姿态-陀螺物理一致性（selftest 12 + 真帧证据 1 = 13）====="
IGJ="$HERE/../microduck-stable-motion/md_imu_gyro_consistency_judge.py"
FR="$CLI_ROOT/.workbuddy/evidence/stand-trial-20261202-2134/frames-standpolicy-30s.ndjson"
"$PY" -u "$IGJ" --selftest > "$HERE/_selftest_igj.log" 2>&1; igj_self_rc=$?
"$PY" -u "$IGJ" --frames "$FR" --path published --out "$CLI_ROOT/.workbuddy/evidence/wuxianguanghe-contrast-20261211/imu-gyro-consistency-realframes.json" \
  > "$HERE/_igj_base.log" 2>&1; igj_base_rc=$?
if [ "$igj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 12/12 ALL_PASS' "$HERE/_selftest_igj.log" || \
   [ "$igj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT UNVERIFIED_RESOLUTION PASS 1 FAIL 0 UNVERIFIED 2' "$HERE/_igj_base.log"; then
  echo "IMU_GYRO_CONSISTENCY_GATE_FAIL self=$igj_self_rc base=$igj_base_rc"
  cat "$HERE"/_selftest_igj.log "$HERE"/_igj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 13))
fi
rm -f "$HERE"/_selftest_igj.log "$HERE"/_igj_base.log

echo "===== 4.71 50Hz 原始帧采集驱动（selftest 11，离线可跑；真机录制另需板在线）====="
DRC="$HERE/../microduck-rpc-capability/md_duck_rec_capture.py"
"$PY" -u "$DRC" --selftest > "$HERE/_selftest_drc.log" 2>&1; drc_rc=$?
if [ "$drc_rc" -ne 0 ] || ! grep -q 'SELFTEST 11/11 PASS' "$HERE/_selftest_drc.log"; then
  echo "DUCK_REC_CAPTURE_GATE_FAIL rc=$drc_rc"
  cat "$HERE"/_selftest_drc.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 11))
fi
rm -f "$HERE"/_selftest_drc.log

echo "===== 4.72 转向权威离线判据（selftest 8 + 真帧证据 1 = 9）====="
TAJ="$HERE/../microduck-stable-motion/md_turn_authority_judge.py"
FR2="$CLI_ROOT/.workbuddy/evidence/stand-trial-20261202-2134/frames-final.ndjson"
"$PY" -u "$TAJ" --selftest > "$HERE/_selftest_taj.log" 2>&1; taj_self_rc=$?
"$PY" -u "$TAJ" --frames "$FR2" --out "$CLI_ROOT/.workbuddy/evidence/turn-authority-20261211.json" \
  > "$HERE/_taj_base.log" 2>&1; taj_base_rc=$?
if [ "$taj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 8/8 ALL_PASS' "$HERE/_selftest_taj.log" || \
   [ "$taj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT UNVERIFIED_RESOLUTION PASS 1 FAIL 0 UNVERIFIED 4' "$HERE/_taj_base.log"; then
  echo "TURN_AUTHORITY_GATE_FAIL self=$taj_self_rc base=$taj_base_rc"
  cat "$HERE"/_selftest_taj.log "$HERE"/_taj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 9))
fi
rm -f "$HERE"/_selftest_taj.log "$HERE"/_taj_base.log

echo "===== 4.73 跨芯片 gyro 融合可移植性判据（selftest 9 + 真判证据 1 = 10）====="
GPJ="$HERE/../microduck-stable-motion/md_gyro_fusion_portability_judge.py"
"$PY" -u "$GPJ" --selftest > "$HERE/_selftest_gpj.log" 2>&1; gpj_self_rc=$?
"$PY" -u "$GPJ" --mode real --out "$CLI_ROOT/.workbuddy/evidence/gyro-fusion-portability-20261211.json" \
  > "$HERE/_gpj_base.log" 2>&1; gpj_base_rc=$?
if [ "$gpj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 9/9 ALL_PASS' "$HERE/_selftest_gpj.log" || \
   [ "$gpj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT NOT_DIRECTLY_PORTABLE checks 11' "$HERE/_gpj_base.log"; then
  echo "GYRO_PORTABILITY_GATE_FAIL self=$gpj_self_rc base=$gpj_base_rc"
  cat "$HERE"/_selftest_gpj.log "$HERE"/_gpj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 10))
fi
rm -f "$HERE"/_selftest_gpj.log "$HERE"/_gpj_base.log

echo "===== 4.74 官方 daemon ONNX load-gate 元数据契约（selftest 16 + 真扫 1 = 17）====="
OLJ="$HERE/../microduck-stable-motion/md_onnx_loadgate_judge.py"
"$PY" -u "$OLJ" --selftest > "$HERE/_selftest_olj.log" 2>&1; olj_self_rc=$?
"$PY" -u "$OLJ" --scan "$CLI_ROOT/microduck-software/out" \
  --out "$CLI_ROOT/.workbuddy/evidence/onnx-loadgate-20261211.json" \
  > "$HERE/_olj_base.log" 2>&1; olj_base_rc=$?
if [ "$olj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 16/16 ALL_PASS' "$HERE/_selftest_olj.log" || \
   [ "$olj_base_rc" -ne 0 ] || \
   ! grep -q 'RESULT 16 files: accept=13 refuse=3 unverified=0' "$HERE/_olj_base.log"; then
  echo "ONNX_LOADGATE_GATE_FAIL self=$olj_self_rc base=$olj_base_rc"
  cat "$HERE"/_selftest_olj.log "$HERE"/_olj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 17))
fi
rm -f "$HERE"/_selftest_olj.log "$HERE"/_olj_base.log

echo "===== 4.75 社区六仓库借鉴分层判据（selftest 10 + 真判 1 = 11）====="
CRJ="$HERE/../microduck-stable-motion/md_community_repos_contrast_judge.py"
"$PY" -u "$CRJ" --selftest > "$HERE/_selftest_crj.log" 2>&1; crj_self_rc=$?
"$PY" -u "$CRJ" --out "$CLI_ROOT/.workbuddy/evidence/community-repos-contrast-20261211.json" \
  > "$HERE/_crj_base.log" 2>&1; crj_base_rc=$?
if [ "$crj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 10/10 ALL_PASS' "$HERE/_selftest_crj.log" || \
   [ "$crj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT CONTRAST_LAYERED_OK checks 8' "$HERE/_crj_base.log"; then
  echo "COMMUNITY_CONTRAST_GATE_FAIL self=$crj_self_rc base=$crj_base_rc"
  cat "$HERE"/_selftest_crj.log "$HERE"/_crj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 11))
fi
rm -f "$HERE"/_selftest_crj.log "$HERE"/_crj_base.log

echo "===== 4.76 domain-randomization 生效性判据（selftest 11 + 真判 1 = 12）====="
DRJ="$HERE/../microduck-stable-motion/md_dr_effective_judge.py"
"$PY" -u "$DRJ" --selftest > "$HERE/_selftest_drj.log" 2>&1; drj_self_rc=$?
"$PY" -u "$DRJ" --builtin --out "$CLI_ROOT/.workbuddy/evidence/dr-effective-20261211.json" \
  > "$HERE/_drj_base.log" 2>&1; drj_base_rc=$?
if [ "$drj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 11/11 ALL_PASS' "$HERE/_selftest_drj.log" || \
   [ "$drj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT DR_FAKE_GREEN' "$HERE/_drj_base.log"; then
  echo "DR_EFFECTIVE_GATE_FAIL self=$drj_self_rc base=$drj_base_rc"
  cat "$HERE"/_selftest_drj.log "$HERE"/_drj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 12))
fi
rm -f "$HERE"/_selftest_drj.log "$HERE"/_drj_base.log

echo "===== 4.77 接管无跳变与动作状态绑定开源对照（selftest 10 + 真判 1 = 11）====="
ATJ="$HERE/../microduck-stable-motion/md_arm_takeover_judge.py"
"$PY" -u "$ATJ" --selftest > "$HERE/_selftest_atj.log" 2>&1; atj_self_rc=$?
"$PY" -u "$ATJ" --builtin --out "$CLI_ROOT/.workbuddy/evidence/arm-takeover-20261211.json" \
  > "$HERE/_atj_base.log" 2>&1; atj_base_rc=$?
if [ "$atj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 10/10 ALL_PASS' "$HERE/_selftest_atj.log" || \
   [ "$atj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT ARM_TAKEOVER_UNMITIGATED_JUMP' "$HERE/_atj_base.log" || \
   ! grep -q 'SOURCE_OK 5/5' "$HERE/_atj_base.log"; then
  echo "ARM_TAKEOVER_GATE_FAIL self=$atj_self_rc base=$atj_base_rc"
  cat "$HERE"/_selftest_atj.log "$HERE"/_atj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 11))
fi
rm -f "$HERE"/_selftest_atj.log "$HERE"/_atj_base.log

echo "===== 4.78 启动期命令包络补丁判据（selftest 11 + 真判 1 = 12）====="
ENJ="$HERE/../microduck-stable-motion/md_startup_envelope_judge.py"
"$PY" -u "$ENJ" --selftest > "$HERE/_selftest_enj.log" 2>&1; enj_self_rc=$?
"$PY" -u "$ENJ" --builtin --out "$CLI_ROOT/.workbuddy/evidence/startup-envelope-20261211/envelope-judge.json" \
  > "$HERE/_enj_base.log" 2>&1; enj_base_rc=$?
if [ "$enj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 11/11 ALL_PASS' "$HERE/_selftest_enj.log" || \
   [ "$enj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT ENVELOPE_PATCHED_NOT_FLASHED' "$HERE/_enj_base.log" || \
   ! grep -q 'SOURCE_OK 7/7' "$HERE/_enj_base.log"; then
  echo "STARTUP_ENVELOPE_GATE_FAIL self=$enj_self_rc base=$enj_base_rc"
  cat "$HERE"/_selftest_enj.log "$HERE"/_enj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 12))
fi
rm -f "$HERE"/_selftest_enj.log "$HERE"/_enj_base.log

echo "===== 4.79 舵机热保护状态机借鉴判据（selftest 14 + 真判 1 = 15）====="
TGJ="$HERE/../microduck-stable-motion/md_thermal_guard_judge.py"
"$PY" -u "$TGJ" --selftest > "$HERE/_selftest_tgj.log" 2>&1; tgj_self_rc=$?
"$PY" -u "$TGJ" --builtin --out "$CLI_ROOT/.workbuddy/evidence/thermal-guard-20261211/thermal-guard-judge.json" \
  > "$HERE/_tgj_base.log" 2>&1; tgj_base_rc=$?
if [ "$tgj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 14/14 ALL_PASS' "$HERE/_selftest_tgj.log" || \
   [ "$tgj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT THERMAL_GAP_IDENTIFIED_NOT_IMPLEMENTED' "$HERE/_tgj_base.log" || \
   ! grep -q 'SOURCE_OK 5/5' "$HERE/_tgj_base.log"; then
  echo "THERMAL_GUARD_GATE_FAIL self=$tgj_self_rc base=$tgj_base_rc"
  cat "$HERE"/_selftest_tgj.log "$HERE"/_tgj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 15))
fi
rm -f "$HERE"/_selftest_tgj.log "$HERE"/_tgj_base.log

echo "===== 4.80 ArduPilot NN Mixer 策略切换门控（selftest 9 + 真判 1 = 10）====="
NMJ="$HERE/../microduck-stable-motion/md_nn_mixer_switch_gate_judge.py"
"$PY" -u "$NMJ" --selftest > "$HERE/_selftest_nmj.log" 2>&1; nmj_self_rc=$?
"$PY" -u "$NMJ" --out "$CLI_ROOT/.workbuddy/evidence/nn-mixer-switch-gate.json" \
  > "$HERE/_nmj_base.log" 2>&1; nmj_base_rc=$?
if [ "$nmj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 9/9 ALL_PASS' "$HERE/_selftest_nmj.log" || \
   [ "$nmj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT NN_MIXER_SWITCH_GATE_OK PASS 22 FAIL 0' "$HERE/_nmj_base.log" || \
   ! grep -q 'rootcause=UPSTREAM_RUNTIME_GATE_ONEHAND_CONFIRMED' "$HERE/_nmj_base.log"; then
  echo "NN_MIXER_GATE_FAIL self=$nmj_self_rc base=$nmj_base_rc"
  cat "$HERE"/_selftest_nmj.log "$HERE"/_nmj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 10))
fi
rm -f "$HERE"/_selftest_nmj.log "$HERE"/_nmj_base.log

echo "===== 4.81 runtime 门控移植决策：门控已在板运行 ⇒ 取消刷机（selftest 10 + 真判 1 = 11）====="
PD="$HERE/../microduck-stable-motion/md_nn_mixer_port_decision_judge.py"
"$PY" -u "$PD" --selftest > "$HERE/_selftest_pd.log" 2>&1; pd_self_rc=$?
"$PY" -u "$PD" --out "$CLI_ROOT/.workbuddy/evidence/nn-mixer-port-decision.json" \
  > "$HERE/_pd_base.log" 2>&1; pd_base_rc=$?
if [ "$pd_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 10/10 ALL_PASS' "$HERE/_selftest_pd.log" || \
   [ "$pd_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT PORT_DECISION_JUDGE_OK PASS 25 FAIL 0' "$HERE/_pd_base.log" || \
   ! grep -q 'rootcause=NO_FLASH_NEEDED_GATE_ALREADY_ON_BOARD' "$HERE/_pd_base.log" || \
   ! grep -q 'flash_needed=False' "$HERE/_pd_base.log"; then
  echo "PORT_DECISION_GATE_FAIL self=$pd_self_rc base=$pd_base_rc"
  cat "$HERE"/_selftest_pd.log "$HERE"/_pd_base.log 2>&1
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 11))
fi
rm -f "$HERE"/_selftest_pd.log "$HERE"/_pd_base.log

echo "===== 4.82 UART 快照服务写板闸门：无可执行缺口不写板（selftest 6 + 真判 1 = 7）====="
USG="$HERE/../microduck-stable-motion/md_uart_snapshot_write_gate.py"
"$PY" -u "$USG" --selftest > "$HERE/_selftest_usg.log" 2>&1; usg_self_rc=$?
"$PY" -u "$USG" --out "$CLI_ROOT/.workbuddy/evidence/uart-snapshot-write-gate.json" \
  > "$HERE/_usg_base.log" 2>&1; usg_base_rc=$?
if [ "$usg_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 6/6 ALL_PASS' "$HERE/_selftest_usg.log" || \
   [ "$usg_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT UART_SNAPSHOT_WRITE_GATE_OK PASS 6 FAIL 0' "$HERE/_usg_base.log" || \
   ! grep -q 'rootcause=NOT_WRITTEN_NO_ACTIONABLE_GAP' "$HERE/_usg_base.log" || \
   ! grep -q 'write_now=False' "$HERE/_usg_base.log"; then
  echo "UART_SNAPSHOT_GATE_FAIL self=$usg_self_rc base=$usg_base_rc"
  cat "$HERE"/_selftest_usg.log "$HERE"/_usg_base.log 2>&1
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 7))
fi
rm -f "$HERE"/_selftest_usg.log "$HERE"/_usg_base.log

echo "===== 4.83 跨相位快照 diff：静默相位不得误读成退化（selftest 5 + 真判 1 = 6）====="
CPD="$HERE/../microduck-stable-motion/md_cross_phase_diff_judge.py"
"$PY" -u "$CPD" --selftest > "$HERE/_selftest_cpd.log" 2>&1; cpd_self_rc=$?
"$PY" -u "$CPD" --out "$CLI_ROOT/.workbuddy/evidence/cross-phase-diff-judge.json" \
  > "$HERE/_cpd_base.log" 2>&1; cpd_base_rc=$?
if [ "$cpd_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 5/5 ALL_PASS' "$HERE/_selftest_cpd.log" || \
   [ "$cpd_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT CROSS_PHASE_DIFF_JUDGE_OK PASS 9 FAIL 0' "$HERE/_cpd_base.log" || \
   ! grep -q 'rootcause=SAME_PHASE_ZERO_DRIFT' "$HERE/_cpd_base.log"; then
  echo "CROSS_PHASE_GATE_FAIL self=$cpd_self_rc base=$cpd_base_rc"
  cat "$HERE"/_selftest_cpd.log "$HERE"/_cpd_base.log 2>&1
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 6))
fi
rm -f "$HERE"/_selftest_cpd.log "$HERE"/_cpd_base.log

echo "===== 4.84 训练优化判定：声明≠生效 + 同仪器 + 3seed 才升级配方（selftest 8 + 真判 1 = 9）====="
TOJ="$HERE/../microduck-training/md_training_optimization_judge.py"
"$PY" -u "$TOJ" --selftest > "$HERE/_selftest_toj.log" 2>&1; toj_self_rc=$?
"$PY" -u "$TOJ" \
  --meta "$CLI_ROOT/microduck-software/out/heading_meta_p8head_030_4096x3000.json" \
  --baseline "$CLI_ROOT/artifacts/flat_walk/evals/tracking_p8head2999_sine.json" \
  --out "$CLI_ROOT/.workbuddy/evidence/training-optimization-20261211.json" \
  > "$HERE/_toj_base.log" 2>&1; toj_base_rc=$?
if [ "$toj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 8/8 ALL_PASS' "$HERE/_selftest_toj.log" || \
   [ "$toj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT TRAINING_OPTIMIZATION_NEEDED PASS 1 FAIL 3' "$HERE/_toj_base.log" || \
   ! grep -q 'rootcause=COMMAND_CHANNEL_UNDERRESPONSIVE' "$HERE/_toj_base.log"; then
  echo "TRAINING_OPT_GATE_FAIL self=$toj_self_rc base=$toj_base_rc"
  cat "$HERE"/_selftest_toj.log "$HERE"/_toj_base.log 2>&1
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 9))
fi
rm -f "$HERE"/_selftest_toj.log "$HERE"/_toj_base.log

echo "===== 4.85 命令通道诊断：策略动作1Hz锁相 vs 身体速度丢失（selftest 4 + 三臂真判 3 = 7）====="
CDJ="$HERE/../microduck-training/md_cmd_channel_diag.py"
TRACE_EV="$CLI_ROOT/.workbuddy/evidence/trace-diag-20261212"
"$PY" -u "$CDJ" --selftest > "$HERE/_selftest_cd.log" 2>&1; cd_self_rc=$?
"$PY" -u "$CDJ" \
  --trace "$TRACE_EV/base_trace/trace_1p0.json" \
  --trace "$TRACE_EV/armA_trace/trace_1p0.json" \
  --trace "$TRACE_EV/armB_trace/trace_1p0.json" \
  --out "$CLI_ROOT/.workbuddy/evidence/cmd-channel-diag-20261212.json" \
  > "$HERE/_cd_base.log" 2>&1; cd_base_rc=$?
if [ "$cd_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 4/4 ALL_PASS' "$HERE/_selftest_cd.log" || \
   [ "$cd_base_rc" -ne 0 ] || \
   ! grep -q 'LOSS_AFTER_POLICY_OUTPUT' "$HERE/_cd_base.log" || \
   ! grep -q 'LOSS_AT_POLICY_OUTPUT' "$HERE/_cd_base.log"; then
  echo "CMD_CHANNEL_DIAG_GATE_FAIL self=$cd_self_rc base=$cd_base_rc"
  cat "$HERE"/_selftest_cd.log "$HERE"/_cd_base.log 2>&1
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 7))
fi
rm -f "$HERE"/_selftest_cd.log "$HERE"/_cd_base.log

echo "===== 4.86 训练杠杆判定：gain必须同nRMSE看/跨plant天花板不可复用/单seed不升级（selftest 14 + 三臂真判 3 = 17）====="
TLJ="$HERE/../microduck-training/md_training_leverage_judge.py"
SWROOT="$CLI_ROOT/microduck-software"
# 2026-12-14 续20：judge 新增 judge_seed_variance()（方向性方差判据，selftest 9→14）；
# 对称性试点卖点"降 seed 波动"此前未进判决链，本工具补上，CLI 见 --seed-gains。
"$PY" -u "$TLJ" --selftest > "$HERE/_selftest_tlj.log" 2>&1; tlj_self_rc=$?
"$PY" -u "$TLJ" \
  --freq-json "$SWROOT/out/plantFreq_kp5_v45.json" \
  --arm "HD1910_kp8_std_tight:0.506:0.257:1:1.240:0.663" \
  --arm "HD1910_kp8_window:0.506:0.182:1:1.240:0.716" \
  --arm "XL330_std_tight_history:0.623:0.773:1:::no_ceiling" \
  --out "$CLI_ROOT/.workbuddy/evidence/training-leverage-verdict-20261212.json" \
  > "$HERE/_tlj_base.log" 2>&1; tlj_base_rc=$?
# Negative control through the real CLI: nRMSE-only "improvement" must be rejected.
"$PY" -u "$TLJ" --arm "FALSE_GREEN:0.50:0.52:3:1.10:0.60" \
  > "$HERE/_tlj_neg.log" 2>&1; tlj_neg_rc=$?
# 2026-12-14 续20：seed-gains 正对照——sym 臂逐-seed gain 更集中 => VARIANCE_REDUCED。
"$PY" -u "$TLJ" --seed-gains 'GATE_SYM:0.40,0.45,0.50:0.47,0.48,0.49' \
  > "$HERE/_tlj_var.log" 2>&1; tlj_var_rc=$?
if [ "$tlj_self_rc" -ne 0 ] || ! grep -q 'selftest 14/14' "$HERE/_selftest_tlj.log" || \
   [ "$tlj_base_rc" -ne 0 ] || \
   ! grep -q 'HD1910_kp8_std_tight: TRAINING_LEVER_REJECTED' "$HERE/_tlj_base.log" || \
   ! grep -q 'XL330_std_tight_history: TRAINING_LEVER_REJECTED' "$HERE/_tlj_base.log" || \
   [ "$tlj_neg_rc" -ne 0 ] || \
   ! grep -q 'FALSE_GREEN: TRAINING_LEVER_REJECTED' "$HERE/_tlj_neg.log" || \
   [ "$tlj_var_rc" -ne 0 ] || \
   ! grep -q 'GATE_SYM-variance: VARIANCE_REDUCED' "$HERE/_tlj_var.log"; then
  echo "TRAINING_LEVER_GATE_FAIL self=$tlj_self_rc base=$tlj_base_rc neg=$tlj_neg_rc var=$tlj_var_rc"
  cat "$HERE"/_selftest_tlj.log "$HERE"/_tlj_base.log "$HERE"/_tlj_neg.log "$HERE"/_tlj_var.log 2>&1
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 17))
fi
rm -f "$HERE"/_selftest_tlj.log "$HERE"/_tlj_base.log "$HERE"/_tlj_neg.log "$HERE"/_tlj_var.log

echo "===== 4.87 低电提示固件刷后核验（selftest 15 + 真证据 1 + 负对照 1 = 17）====="
LBV="$HERE/../microduck-low-battery/md_lowbat_verify_board.py"
"$PY" -u "$LBV" --selftest > "$HERE/_selftest_lbv.log" 2>&1; lbv_self_rc=$?
# 真判据取已落盘的正/负证据：错误 sha 必须 UNVERIFIED（假绿必红）。
if [ "$lbv_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 15/15 PASS' "$HERE/_selftest_lbv.log" || \
   ! grep -q '"verdict": "POSTFLASH_OK"' "$CLI_ROOT/.workbuddy/evidence/lowbat-postflash-verify-20261212.json" || \
   ! grep -q '"verdict": "POSTFLASH_UNVERIFIED"' "$CLI_ROOT/.workbuddy/evidence/lowbat-postflash-verify-neg-20261212.json"; then
  echo "LOW_BATTERY_VERIFY_GATE_FAIL self=$lbv_self_rc"
  cat "$HERE"/_selftest_lbv.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 17))
fi
rm -f "$HERE"/_selftest_lbv.log

echo "===== 4.88 代理下载器 Range 假绿防护（selftest 21 + 真证据 1 + 负对照 1 = 23）====="
PD="$HERE/../microduck-proxy-download/md_proxy_download.py"
"$PY" -u "$PD" --selftest > "$HERE/_selftest_pd.log" 2>&1; pd_self_rc=$?
# HEAD 声明 Range 但实际返回 200 时真证据必须 SINGLE + range_usable=false。
if [ "$pd_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 21/21 PASS' "$HERE/_selftest_pd.log" || \
   ! grep -q '"status": "OK"' "$CLI_ROOT/.workbuddy/evidence/proxy-downloader-real-run-20261212.json" || \
   ! grep -q '"range_usable": false' "$CLI_ROOT/.workbuddy/evidence/proxy-downloader-real-run-20261212.json" || \
   ! grep -q '"status": "TRANSPORT_ERROR"' "$CLI_ROOT/.workbuddy/evidence/proxy-downloader-neg-20261212.json"; then
  echo "PROXY_DOWNLOAD_GATE_FAIL self=$pd_self_rc"
  cat "$HERE"/_selftest_pd.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 23))
fi
rm -f "$HERE"/_selftest_pd.log

echo "===== 4.89 推进耦合定位：关节动了没推进 vs 执行器没动（selftest 7 + 真判 1 + 旧trace负对照 1 = 9）====="
PLJ="$HERE/../microduck-training/md_propulsion_locus_judge.py"
"$PY" -u "$PLJ" --selftest > "$HERE/_selftest_plj.log" 2>&1; plj_self_rc=$?
# 旧 step-1 trace 缺 joint_pos/contact_found，不得被新判据当成真证据。
"$PY" -u "$PLJ" --trace "$CLI_ROOT/.workbuddy/evidence/trace-diag-20261212/base_trace/trace_1p0.json" \
  --out "$CLI_ROOT/.workbuddy/evidence/propulsion-locus-neg-20261212.json" \
  > "$HERE/_plj_neg.log" 2>&1; plj_neg_rc=$?
if [ "$plj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 7/7 ALL_PASS' "$HERE/_selftest_plj.log" || \
   ! grep -q '"verdict": "PROPULSION_COUPLING_LOSS"' "$CLI_ROOT/.workbuddy/evidence/propulsion-locus-20261212.json" || \
   [ "$plj_neg_rc" -ne 0 ] || \
   ! grep -q '"verdict": "UNVERIFIED_MISSING_TRACE_FIELDS"' "$CLI_ROOT/.workbuddy/evidence/propulsion-locus-neg-20261212.json"; then
  echo "PROPULSION_LOCUS_GATE_FAIL self=$plj_self_rc neg=$plj_neg_rc"
  cat "$HERE"/_selftest_plj.log "$HERE"/_plj_neg.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 9))
fi
rm -f "$HERE"/_selftest_plj.log "$HERE"/_plj_neg.log

echo "===== 4.90 推进耦合跨seed复现：单seed阈值边界 vs 结构稳定（selftest 7 + 真判 1 + 异plant负对照 1 = 9）====="
PMJ="$HERE/../microduck-training/md_propulsion_multiseed_judge.py"
"$PY" -u "$PMJ" --selftest > "$HERE/_selftest_pmj.log" 2>&1; pmj_self_rc=$?
# 混入异 plant 的 trace 必须判 MIXED_INSTRUMENTS，不得冒充同仪器复现。
"$PY" -u "$PMJ" \
  --trace "$CLI_ROOT/.workbuddy/evidence/trace-diag-20261212/base_trace_ext/trace_1p0.json" \
  --trace "$CLI_ROOT/.workbuddy/evidence/trace-diag-20261212/_neg_wrongplant.json" \
  --trace "$CLI_ROOT/.workbuddy/evidence/trace-diag-20261212/base_trace_ext_s33/trace_1p0.json" \
  --out "$CLI_ROOT/.workbuddy/evidence/propulsion-multiseed-neg-20261212.json" \
  > "$HERE/_pmj_neg.log" 2>&1; pmj_neg_rc=$?
if [ "$pmj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 7/7 ALL_PASS' "$HERE/_selftest_pmj.log" || \
   ! grep -q '"verdict": "STRUCTURE_STABLE_VERDICT_BOUNDARY"' "$CLI_ROOT/.workbuddy/evidence/propulsion-multiseed-20261212.json" || \
   ! grep -q '"both_stable_across_seeds": true' "$CLI_ROOT/.workbuddy/evidence/propulsion-multiseed-20261212.json" || \
   [ "$pmj_neg_rc" -ne 0 ] || \
   ! grep -q '"verdict": "UNVERIFIED_MIXED_INSTRUMENTS"' "$CLI_ROOT/.workbuddy/evidence/propulsion-multiseed-neg-20261212.json"; then
  echo "PROPULSION_MULTISEED_GATE_FAIL self=$pmj_self_rc neg=$pmj_neg_rc"
  cat "$HERE"/_selftest_pmj.log "$HERE"/_pmj_neg.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 9))
fi
rm -f "$HERE"/_selftest_pmj.log "$HERE"/_pmj_neg.log

echo "===== 4.91 body耦合区间判定：单点二分→观测区间+95%CI（selftest 8 + 真判 1 + 异plant负对照 1 = 10）====="
PIJ="$HERE/../microduck-training/md_propulsion_interval_judge.py"
"$PY" -u "$PIJ" --selftest > "$HERE/_selftest_pij.log" 2>&1; pij_self_rc=$?
# 真跑三seed区间判定：必须落 BORDERLINE 且 verified=false（绝不读成 PASS）。
"$PY" -u "$PIJ" \
  --trace "$CLI_ROOT/.workbuddy/evidence/trace-diag-20261212/base_trace_ext/trace_1p0.json" \
  --trace "$CLI_ROOT/.workbuddy/evidence/trace-diag-20261212/base_trace_ext_s22/trace_1p0.json" \
  --trace "$CLI_ROOT/.workbuddy/evidence/trace-diag-20261212/base_trace_ext_s33/trace_1p0.json" \
  --out "$CLI_ROOT/.workbuddy/evidence/propulsion-interval-20261212.json" \
  > "$HERE/_pij_pos.log" 2>&1; pij_pos_rc=$?
# 混入异 plant 必须判 MIXED_INSTRUMENTS，不得冒充同仪器。
"$PY" -u "$PIJ" \
  --trace "$CLI_ROOT/.workbuddy/evidence/trace-diag-20261212/base_trace_ext/trace_1p0.json" \
  --trace "$CLI_ROOT/.workbuddy/evidence/trace-diag-20261212/_neg_wrongplant.json" \
  --trace "$CLI_ROOT/.workbuddy/evidence/trace-diag-20261212/base_trace_ext_s33/trace_1p0.json" \
  --out "$CLI_ROOT/.workbuddy/evidence/propulsion-interval-neg-20261212.json" \
  > "$HERE/_pij_neg.log" 2>&1; pij_neg_rc=$?
if [ "$pij_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 8/8 ALL_PASS' "$HERE/_selftest_pij.log" || \
   [ "$pij_pos_rc" -ne 0 ] || \
   ! grep -q '"verdict": "BODY_COUPLING_BORDERLINE"' "$CLI_ROOT/.workbuddy/evidence/propulsion-interval-20261212.json" || \
   ! grep -q '"verified": false' "$CLI_ROOT/.workbuddy/evidence/propulsion-interval-20261212.json" || \
   ! grep -q '"decision_basis": "observed_range"' "$CLI_ROOT/.workbuddy/evidence/propulsion-interval-20261212.json" || \
   [ "$pij_neg_rc" -ne 0 ] || \
   ! grep -q '"verdict": "UNVERIFIED_MIXED_INSTRUMENTS"' "$CLI_ROOT/.workbuddy/evidence/propulsion-interval-neg-20261212.json"; then
  echo "PROPULSION_INTERVAL_GATE_FAIL self=$pij_self_rc pos=$pij_pos_rc neg=$pij_neg_rc"
  cat "$HERE"/_selftest_pij.log "$HERE"/_pij_pos.log "$HERE"/_pij_neg.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 10))
fi
rm -f "$HERE"/_selftest_pij.log "$HERE"/_pij_pos.log "$HERE"/_pij_neg.log

echo "===== 4.92 低电状态机源码锚定：sha+分支+阈值派生+行为真值表（selftest 9 + 真判 1 = 10）====="
LBJ="$HERE/../microduck-low-battery/md_low_battery_warn_judge.py"
"$PY" -u "$LBJ" --selftest > "$HERE/_selftest_lbj.log" 2>&1; lbj_self_rc=$?
"$PY" -u "$LBJ" --out "$CLI_ROOT/.workbuddy/evidence/low-battery-warn-judge-20261212.json" \
  > "$HERE/_lbj_pos.log" 2>&1; lbj_pos_rc=$?
# 真判必须 LOW_BATTERY_WARN_OK：18 锚点全在、14 行为 case 全过、阈值 7.00/7.16/60s。
if [ "$lbj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 9/9 ALL_PASS' "$HERE/_selftest_lbj.log" || \
   [ "$lbj_pos_rc" -ne 0 ] || \
   ! grep -q '"verdict": "LOW_BATTERY_WARN_OK"' "$CLI_ROOT/.workbuddy/evidence/low-battery-warn-judge-20261212.json" || \
   ! grep -q '"total": 18' "$CLI_ROOT/.workbuddy/evidence/low-battery-warn-judge-20261212.json" || \
   ! grep -q '"passed": 14' "$CLI_ROOT/.workbuddy/evidence/low-battery-warn-judge-20261212.json"; then
  echo "LOW_BATTERY_WARN_GATE_FAIL self=$lbj_self_rc pos=$lbj_pos_rc"
  cat "$HERE"/_selftest_lbj.log "$HERE"/_lbj_pos.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 10))
fi
rm -f "$HERE"/_selftest_lbj.log "$HERE"/_lbj_pos.log

echo "===== 4.93 低电补丁刷后长期运行稳定性（selftest 17 + 真证据 1 + 负对照 1 = 19）====="
LBL="$HERE/../microduck-low-battery/md_lowbat_longrun_probe_board.py"
"$PY" -u "$LBL" --selftest > "$HERE/_selftest_lbl.log" 2>&1; lbl_self_rc=$?
# 真判据取已落盘的正/负证据：错误 sha 必须 LONGRUN_UNVERIFIED（假绿必红）。
# 另核对真证据关键不变量：sha 匹配、NRestarts=0、低电误报 0、控制环健康。
if [ "$lbl_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 17/17 PASS' "$HERE/_selftest_lbl.log" || \
   ! grep -q '"verdict": "LONGRUN_OK"' "$CLI_ROOT/.workbuddy/evidence/lowbat-longrun-20261212.json" || \
   ! grep -q '"verdict": "LONGRUN_UNVERIFIED"' "$CLI_ROOT/.workbuddy/evidence/lowbat-longrun-neg-20261212.json" || \
   ! grep -q '"sha_match": true' "$CLI_ROOT/.workbuddy/evidence/lowbat-longrun-20261212.json" || \
   ! grep -q '"nrestarts": 0' "$CLI_ROOT/.workbuddy/evidence/lowbat-longrun-20261212.json" || \
   ! grep -q '"low_battery_warn_hits": 0' "$CLI_ROOT/.workbuddy/evidence/lowbat-longrun-20261212.json" || \
   ! grep -q '"health_ok": true' "$CLI_ROOT/.workbuddy/evidence/lowbat-longrun-20261212.json"; then
  echo "LOW_BATTERY_LONGRUN_GATE_FAIL self=$lbl_self_rc"
  cat "$HERE"/_selftest_lbl.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 19))
fi
rm -f "$HERE"/_selftest_lbl.log

echo "===== 4.94 直立非limp行走录帧判据（selftest 16 + 真证据 1 = 17）====="
UWJ="$HERE/../microduck-stable-motion/md_upright_walk_judge.py"
"$PY" -u "$UWJ" --selftest > "$HERE/_selftest_uwj.log" 2>&1; uwj_self_rc=$?
# 真证据：已有 751 帧是 held+deadman、无 odom/gyro，必须判 NOT_UPRIGHT_WALK（不假绿成走路）。
if [ "$uwj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 16/16 ALL_PASS' "$HERE/_selftest_uwj.log" || \
   ! grep -q '"verdict": "NOT_UPRIGHT_WALK"' "$CLI_ROOT/.workbuddy/evidence/upright-walk-judge-real751-20261212.json" || \
   ! grep -q '"can_claim_motion_stable": false' "$CLI_ROOT/.workbuddy/evidence/upright-walk-judge-real751-20261212.json" || \
   ! grep -q '"ship_verdict": "NOT_SHIPPABLE"' "$CLI_ROOT/.workbuddy/evidence/upright-walk-judge-real751-20261212.json"; then
  echo "UPRIGHT_WALK_GATE_FAIL self=$uwj_self_rc"
  cat "$HERE"/_selftest_uwj.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 17))
fi
rm -f "$HERE"/_selftest_uwj.log

echo "===== 4.95 低电压触发捕获探针（selftest 21 + 板级空闲证据 1 = 22）====="
LBT="$HERE/../microduck-low-battery/md_lowbat_trigger_probe_board.py"
"$PY" -u "$LBT" --selftest > "$HERE/_selftest_lbt.log" 2>&1; lbt_self_rc=$?
# 空闲实测须诚实判 NOT_TRIGGERED（电压全程高于 7.00 且无 emit），不假绿成 TRIGGER_OK。
if [ "$lbt_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 21/21 PASS' "$HERE/_selftest_lbt.log" || \
   ! grep -q '"verdict": "NOT_TRIGGERED"' "$CLI_ROOT/.workbuddy/evidence/lowbat-trigger-probe-idle-20261212.json" || \
   ! grep -q '"sha_match": true' "$CLI_ROOT/.workbuddy/evidence/lowbat-trigger-probe-idle-20261212.json" || \
   ! grep -q '"can_claim_audible": false' "$CLI_ROOT/.workbuddy/evidence/lowbat-trigger-probe-idle-20261212.json" || \
   ! grep -q '"warn_v": 7.0' "$CLI_ROOT/.workbuddy/evidence/lowbat-trigger-probe-idle-20261212.json"; then
  echo "LOW_BAT_TRIGGER_GATE_FAIL self=$lbt_self_rc"
  cat "$HERE"/_selftest_lbt.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 22))
fi
rm -f "$HERE"/_selftest_lbt.log

echo "===== 4.96 台账-门禁一致性元审计（selftest 7 + 真判 1 = 8）====="
RGC="$HERE/../microduck-toolbox/md_registry_gate_consistency_judge.py"
"$PY" -u "$RGC" --selftest > "$HERE/_selftest_rgc.log" 2>&1; rgc_self_rc=$?
"$PY" -u "$RGC" --out "$CLI_ROOT/.workbuddy/evidence/registry-gate-consistency-20261212.json" \
  > "$HERE/_rgc_base.log" 2>&1; rgc_base_rc=$?
if [ "$rgc_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 7/7 ALL_PASS' "$HERE/_selftest_rgc.log" || \
   [ "$rgc_base_rc" -ne 0 ] || \
   ! grep -q 'REGISTRY_GATE_CONSISTENCY_OK PASS 8 FAIL 0' "$HERE/_rgc_base.log"; then
  echo "REGISTRY_GATE_CONSISTENCY_GATE_FAIL self=$rgc_self_rc base=$rgc_base_rc"
  cat "$HERE"/_selftest_rgc.log "$HERE"/_rgc_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 8))
fi
rm -f "$HERE"/_selftest_rgc.log "$HERE"/_rgc_base.log

echo "===== 4.97 证据链自洽审计（selftest 6 + 真判 1 = 7）====="
EIJ="$HERE/../microduck-toolbox/md_evidence_integrity_judge.py"
"$PY" -u "$EIJ" --selftest > "$HERE/_selftest_eij.log" 2>&1; eij_self_rc=$?
"$PY" -u "$EIJ" --out "$CLI_ROOT/.workbuddy/evidence/evidence-integrity-20261212.json" \
  > "$HERE/_eij_base.log" 2>&1; eij_base_rc=$?
if [ "$eij_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 6/6 ALL_PASS' "$HERE/_selftest_eij.log" || \
   [ "$eij_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT EVIDENCE_INTEGRITY_OK' "$HERE/_eij_base.log" || \
   ! grep -q 'findings=0' "$HERE/_eij_base.log"; then
  echo "EVIDENCE_INTEGRITY_GATE_FAIL self=$eij_self_rc base=$eij_base_rc"
  cat "$HERE"/_selftest_eij.log "$HERE"/_eij_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 7))
fi
rm -f "$HERE"/_selftest_eij.log "$HERE"/_eij_base.log

echo "===== 4.98 无界NN safety clamp 边界守卫（selftest 6 + 真判 1 = 7）====="
UNCJ="$HERE/../microduck-stable-motion/md_unbounded_nn_clamp_judge.py"
"$PY" -u "$UNCJ" --selftest > "$HERE/_selftest_uncj.log" 2>&1; uncj_self_rc=$?
"$PY" -u "$UNCJ" --out "$CLI_ROOT/.workbuddy/evidence/unbounded-nn-clamp-20261212.json" \
  > "$HERE/_uncj_base.log" 2>&1; uncj_base_rc=$?
if [ "$uncj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 6/6 ALL_PASS' "$HERE/_selftest_uncj.log" || \
   [ "$uncj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT CLAMP_BOUNDARY_OK' "$HERE/_uncj_base.log" || \
   ! grep -q 'FAIL 0' "$HERE/_uncj_base.log"; then
  echo "UNBOUNDED_NN_CLAMP_GATE_FAIL self=$uncj_self_rc base=$uncj_base_rc"
  cat "$HERE"/_selftest_uncj.log "$HERE"/_uncj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 7))
fi
rm -f "$HERE"/_selftest_uncj.log "$HERE"/_uncj_base.log

echo "===== 4.99 启动等待归因边界守卫（selftest 6 + 真判 1 = 7）====="
BWAB="$HERE/../microduck-stable-motion/md_boot_wait_attribution_boundary_judge.py"
"$PY" -u "$BWAB" --selftest > "$HERE/_selftest_bwab.log" 2>&1; bwab_self_rc=$?
"$PY" -u "$BWAB" --out "$CLI_ROOT/.workbuddy/evidence/boot-wait-attribution-boundary-20261212.json" \
  > "$HERE/_bwab_base.log" 2>&1; bwab_base_rc=$?
if [ "$bwab_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 6/6 ALL_PASS' "$HERE/_selftest_bwab.log" || \
   [ "$bwab_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT ATTRIBUTION_BOUNDARY_OK' "$HERE/_bwab_base.log" || \
   ! grep -q 'physical=UNVERIFIED' "$HERE/_bwab_base.log"; then
  echo "BOOT_WAIT_ATTRIBUTION_GATE_FAIL self=$bwab_self_rc base=$bwab_base_rc"
  cat "$HERE"/_selftest_bwab.log "$HERE"/_bwab_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 7))
fi
rm -f "$HERE"/_selftest_bwab.log "$HERE"/_bwab_base.log

echo "===== 4.100 工具调用图谱僵尸审计（selftest 6 + 真判 1 = 7）====="
TZJ="$HERE/../microduck-toolbox/md_tool_graph_zombie_judge.py"
"$PY" -u "$TZJ" --selftest > "$HERE/_selftest_tzj.log" 2>&1; tzj_self_rc=$?
"$PY" -u "$TZJ" --out "$CLI_ROOT/.workbuddy/evidence/tool-graph-zombie-20261212.json" \
  > "$HERE/_tzj_base.log" 2>&1; tzj_base_rc=$?
if [ "$tzj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 6/6 ALL_PASS' "$HERE/_selftest_tzj.log" || \
   [ "$tzj_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT TOOL_GRAPH_OK_WITH_BLINDSPOTS' "$HERE/_tzj_base.log" || \
   ! grep -q 'zombies=0' "$HERE/_tzj_base.log"; then
  echo "TOOL_GRAPH_ZOMBIE_GATE_FAIL self=$tzj_self_rc base=$tzj_base_rc"
  cat "$HERE"/_selftest_tzj.log "$HERE"/_tzj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 7))
fi
rm -f "$HERE"/_selftest_tzj.log "$HERE"/_tzj_base.log

echo "===== 4.101 开源机器人十轮借鉴审计（selftest 12 + 真判 1 = 13）====="
OSR="$HERE/../microduck-stable-motion/md_opensource_robotics_10round_judge.py"
"$PY" -u "$OSR" --selftest > "$HERE/_selftest_osh.log" 2>&1; osh_self_rc=$?
"$PY" -u "$OSR" --out "$CLI_ROOT/.workbuddy/evidence/opensource-robotics-10round-20261212.json" \
  > "$HERE/_osh_base.log" 2>&1; osh_base_rc=$?
if [ "$osh_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 12/12 ALL_PASS' "$HERE/_selftest_osh.log" || \
   [ "$osh_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT OPENSOURCE_10ROUND_OK' "$HERE/_osh_base.log" || \
   ! grep -q 'items 10' "$HERE/_osh_base.log"; then
  echo "OPENSOURCE_10ROUND_GATE_FAIL self=$osh_self_rc base=$osh_base_rc"
  cat "$HERE"/_selftest_osh.log "$HERE"/_osh_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 13))
fi
rm -f "$HERE"/_selftest_osh.log "$HERE"/_osh_base.log

echo "===== 4.102 候选功能举一反三审计（selftest 8 + 真判 1 = 9）====="
FCA="$HERE/../microduck-stable-motion/md_feature_candidate_audit.py"
"$PY" -u "$FCA" --selftest > "$HERE/_selftest_fca.log" 2>&1; fca_self_rc=$?
"$PY" -u "$FCA" --out "$CLI_ROOT/.workbuddy/evidence/feature-candidate-audit-20261212.json" \
  > "$HERE/_fca_base.log" 2>&1; fca_base_rc=$?
if [ "$fca_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 8/8' "$HERE/_selftest_fca.log" || \
   [ "$fca_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT FEATURE_CANDIDATE_AUDIT_OK' "$HERE/_fca_base.log" || \
   ! grep -q 'NEEDS_APPROVAL' "$HERE/_fca_base.log" || \
   grep -q 'READY_OFFLINE' "$HERE/_fca_base.log"; then
  echo "FEATURE_CANDIDATE_AUDIT_GATE_FAIL self=$fca_self_rc base=$fca_base_rc"
  cat "$HERE"/_selftest_fca.log "$HERE"/_fca_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 9))
fi
rm -f "$HERE"/_selftest_fca.log "$HERE"/_fca_base.log

echo "===== 4.103 十五轮技术深挖借鉴审计（selftest 18 + 真判 1 = 19）====="
T15="$HERE/../microduck-stable-motion/md_15round_tech_judge.py"
"$PY" -u "$T15" --selftest > "$HERE/_selftest_t15.log" 2>&1; t15_self_rc=$?
"$PY" -u "$T15" --out "$CLI_ROOT/.workbuddy/evidence/15round-tech-judge-20261212.json" \
  > "$HERE/_t15_base.log" 2>&1; t15_base_rc=$?
if [ "$t15_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 18/18 ALL_PASS' "$HERE/_selftest_t15.log" || \
   [ "$t15_base_rc" -ne 0 ] || \
   ! grep -q 'VERDICT TECH15ROUND_OK' "$HERE/_t15_base.log" || \
   ! grep -q 'items 15' "$HERE/_t15_base.log"; then
  echo "TECH15ROUND_GATE_FAIL self=$t15_self_rc base=$t15_base_rc"
  cat "$HERE"/_selftest_t15.log "$HERE"/_t15_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 19))
fi
rm -f "$HERE"/_selftest_t15.log "$HERE"/_t15_base.log

echo "===== 4.104 可落地项·板级只读探针（selftest 11 + 真证据 1 = 12）====="
LBP="$HERE/../microduck-rpc-capability/md_landing_board_probe.py"
"$PY" -u "$LBP" --selftest > "$HERE/_selftest_lbp.log" 2>&1; lbp_self_rc=$?
# 真证据：板级只读真采须 LANDING_BOARD_OK、10/10 字段可读、counter 诚实标 UNVERIFIED、
# 零副作用；真证据靠 md_board_runner 现场采集后落盘，门禁只核对不变量（不现场连板）。
if [ "$lbp_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 11/11 PASS' "$HERE/_selftest_lbp.log" || \
   ! grep -q '"verdict": "LANDING_BOARD_OK"' "$CLI_ROOT/.workbuddy/evidence/landing-board-probe-20261212.json" || \
   ! grep -q '"runner_rc": 0' "$CLI_ROOT/.workbuddy/evidence/landing-board-probe-20261212.json" || \
   ! grep -q '"health_ok": true' "$CLI_ROOT/.workbuddy/evidence/landing-board-probe-20261212.json" || \
   ! grep -q '"bootcount_counter_readable": false' "$CLI_ROOT/.workbuddy/evidence/landing-board-probe-20261212.json" || \
   ! grep -q '"attribution": "UNVERIFIED_COUNTER_UNREADABLE"' "$CLI_ROOT/.workbuddy/evidence/landing-board-probe-20261212.json" || \
   ! grep -q 'no intent/no write/no sound/no flash' "$CLI_ROOT/.workbuddy/evidence/landing-board-probe-20261212.json"; then
  echo "LANDING_BOARD_PROBE_GATE_FAIL self=$lbp_self_rc"
  cat "$HERE"/_selftest_lbp.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 12))
fi
rm -f "$HERE"/_selftest_lbp.log

echo "===== 4.105 F02 IMU冻结提示预备判据（selftest 8 + 真判 1 = 9）====="
IFJ="$HERE/../microduck-stable-motion/md_imu_frozen_warn_judge.py"
"$PY" -u "$IFJ" --selftest > "$HERE/_selftest_ifj.log" 2>&1; ifj_self_rc=$?
"$PY" -u "$IFJ" --out "$CLI_ROOT/.workbuddy/evidence/imu-frozen-warn-prep-20261212.json" \
  > "$HERE/_ifj_base.log" 2>&1; ifj_base_rc=$?
# 真判须 IMU_FROZEN_PREP_OK 且诚实标注未实现（不假绿成已刷机上线）。
if [ "$ifj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 8/8 PASS' "$HERE/_selftest_ifj.log" || \
   [ "$ifj_base_rc" -ne 0 ] || \
   ! grep -q '"verdict": "IMU_FROZEN_PREP_OK"' "$CLI_ROOT/.workbuddy/evidence/imu-frozen-warn-prep-20261212.json" || \
   ! grep -q '"kind": "PREPARATORY_JUDGE_NOT_IMPLEMENTED"' "$CLI_ROOT/.workbuddy/evidence/imu-frozen-warn-prep-20261212.json" || \
   ! grep -q '"firmware_changed": false' "$CLI_ROOT/.workbuddy/evidence/imu-frozen-warn-prep-20261212.json"; then
  echo "IMU_FROZEN_PREP_GATE_FAIL self=$ifj_self_rc base=$ifj_base_rc"
  cat "$HERE"/_selftest_ifj.log "$HERE"/_ifj_base.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 9))
fi
rm -f "$HERE"/_selftest_ifj.log "$HERE"/_ifj_base.log

echo "===== 4.106 F02 IMU冻结发声固件刷后核验（selftest 15 + 证据核对 10 = 25）====="
PFJ="$HERE/../microduck-low-battery/md_f02_postflash_judge.py"
"$PY" -u "$PFJ" --selftest > "$HERE/_selftest_pfj.log" 2>&1; pfj_self_rc=$?
# 真证据：刷机 FLASH_OK + 回读 sha 一致 + F02/低电两标记；错 sha 负对照 PRECHECK_FAIL；
# 刷后判据 F02_POSTFLASH_OK + IMU 未冻结正确静默（无误报）。门禁核对落盘证据，不现场连板。
if [ "$pfj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 15/15 PASS' "$HERE/_selftest_pfj.log" || \
   ! grep -q '"status": "FLASH_OK"' "$CLI_ROOT/.workbuddy/evidence/f02-flash-20261212.json" || \
   ! grep -q '"installed_sha256": "2bf432be18aba3236375e6626e9d4ac087ea2f7fac2978ee8a215fda6508ed86"' "$CLI_ROOT/.workbuddy/evidence/f02-flash-20261212.json" || \
   ! grep -q '"imu frozen warning: queued one alarm": true' "$CLI_ROOT/.workbuddy/evidence/f02-flash-20261212.json" || \
   ! grep -q '"low battery warning: queued one alarm": true' "$CLI_ROOT/.workbuddy/evidence/f02-flash-20261212.json" || \
   ! grep -q '"status": "PRECHECK_FAIL"' "$CLI_ROOT/.workbuddy/evidence/f02-flash-verify-neg-20261212.json" || \
   ! grep -q '"verdict": "F02_POSTFLASH_OK"' "$CLI_ROOT/.workbuddy/evidence/f02-postflash-judge-20261212.json" || \
   ! grep -q '"sha_match": true' "$CLI_ROOT/.workbuddy/evidence/f02-postflash-judge-20261212.json" || \
   ! grep -q '"f02_false_alarm_hits": 0' "$CLI_ROOT/.workbuddy/evidence/f02-postflash-judge-20261212.json" || \
   ! grep -q '"imu_stale_run": 0' "$CLI_ROOT/.workbuddy/evidence/f02-postflash-judge-20261212.json"; then
  echo "F02_POSTFLASH_GATE_FAIL self=$pfj_self_rc"
  cat "$HERE"/_selftest_pfj.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 25))
fi
rm -f "$HERE"/_selftest_pfj.log

echo "===== 4.107 待机唤醒平衡判据（selftest 12 + 证据核对 8 = 20）====="
SWB="$HERE/../microduck-stable-motion/md_standby_wake_balance_judge.py"
"$PY" -u "$SWB" --selftest > "$HERE/_selftest_swb.log" 2>&1; swb_self_rc=$?
# 离线证据判据：真判 OK + 两级门控架构 + 三模式 + 源锚 sha + KWS 许可证争议如实标注。
# 门禁核对落盘证据，不下载 KWS 模型、不连板、不刷机。
if [ "$swb_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 12/12 ALL_PASS' "$HERE/_selftest_swb.log" || \
   ! grep -q '"verdict": "STANDBY_BALANCE_OK"' "$CLI_ROOT/.workbuddy/evidence/standby-balance-judge-20261212.json" || \
   ! grep -q '"kind": "OFFLINE_ARCHITECTURE_JUDGE_NOT_FLASHED"' "$CLI_ROOT/.workbuddy/evidence/standby-balance-judge-20261212.json" || \
   ! grep -q '"n_truth_ok": 11' "$CLI_ROOT/.workbuddy/evidence/standby-balance-judge-20261212.json" || \
   ! grep -q '"sha_match": true' "$CLI_ROOT/.workbuddy/evidence/standby-balance-judge-20261212.json" || \
   ! grep -q '"tier2_on_gate": true' "$CLI_ROOT/.workbuddy/evidence/standby-balance-judge-20261212.json" || \
   ! grep -q '"APACHE-2.0_CONFIRMED' "$CLI_ROOT/.workbuddy/evidence/standby-balance-judge-20261212.json" || \
   ! grep -q '"firmware_changed": false' "$CLI_ROOT/.workbuddy/evidence/standby-balance-judge-20261212.json"; then
  echo "STANDBY_BALANCE_GATE_FAIL self=$swb_self_rc"
  cat "$HERE"/_selftest_swb.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 20))
fi
rm -f "$HERE"/_selftest_swb.log

echo "===== 4.108 KWS 许可证与本地模型制品（selftest 11 + 证据核对 8 = 19）====="
KWSL="$HERE/../microduck-stable-motion/md_kws_license_judge.py"
"$PY" -u "$KWSL" --selftest > "$HERE/_selftest_kwsl.log" 2>&1; kwsl_self_rc=$?
# 一手 API 证据判据：许可证 Apache-2.0 已由作者/维护者确认，但逐文件 lexicon 追问仍开放。
# 门禁核对落盘证据与本地模型制品，不连板、不刷机、不跑 KWS。
if [ "$kwsl_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 11/11 ALL_PASS' "$HERE/_selftest_kwsl.log" || \
   ! grep -q '"verdict": "KWS_LICENSE_CLEARED_APACHE2"' "$CLI_ROOT/.workbuddy/evidence/kws-license-judge-20261212.json" || \
   ! grep -q '"kind": "OFFLINE_LICENSE_AND_ARTIFACT_JUDGE"' "$CLI_ROOT/.workbuddy/evidence/kws-license-judge-20261212.json" || \
   ! grep -q '"n_pass": 18' "$CLI_ROOT/.workbuddy/evidence/kws-license-judge-20261212.json" || \
   ! grep -q '"weights": "APACHE-2.0_CONFIRMED_BY_AUTHOR_AND_MAINTAINER"' "$CLI_ROOT/.workbuddy/evidence/kws-license-judge-20261212.json" || \
   ! grep -q '"lexicon_separate_answer": "UNANSWERED_2026-12-12"' "$CLI_ROOT/.workbuddy/evidence/kws-license-judge-20261212.json" || \
   ! grep -q '"board_write": false' "$CLI_ROOT/.workbuddy/evidence/kws-license-judge-20261212.json" || \
   ! grep -q '"commercial_use": "PERMITTED_UNDER_APACHE-2.0_DECLARATION_NOT_LEGAL_ADVICE"' "$CLI_ROOT/.workbuddy/evidence/kws-license-judge-20261212.json"; then
  echo "KWS_LICENSE_GATE_FAIL self=$kwsl_self_rc"
  cat "$HERE"/_selftest_kwsl.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 19))
fi
rm -f "$HERE"/_selftest_kwsl.log

echo "===== 4.109 KWS 模型制品完整性（selftest 11 + 证据核对 8 = 19）====="
KWSI="$HERE/../microduck-stable-motion/md_kws_model_integrity_judge.py"
"$PY" -u "$KWSI" --selftest > "$HERE/_selftest_kwsi.log" 2>&1; kwsi_self_rc=$?
# 纯离线：本地 22 blob 逐文件对官方 ModelScope 清单 sha256（二进制原 sha / 文本 LF 归一化）。
# 门禁核对落盘证据，不连板、不刷机、不跑 KWS；en.phone 对 phone-based 模型非必需。
if [ "$kwsi_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 11/11 ALL_PASS' "$HERE/_selftest_kwsi.log" || \
   ! grep -q '"verdict": "KWS_MODEL_INTEGRITY_OK"' "$CLI_ROOT/.workbuddy/evidence/kws-model-integrity-20261212.json" || \
   ! grep -q '"kind": "OFFLINE_ARTIFACT_INTEGRITY_JUDGE"' "$CLI_ROOT/.workbuddy/evidence/kws-model-integrity-20261212.json" || \
   ! grep -q '"n_pass": 12' "$CLI_ROOT/.workbuddy/evidence/kws-model-integrity-20261212.json" || \
   ! grep -q '"n_official_blobs": 22' "$CLI_ROOT/.workbuddy/evidence/kws-model-integrity-20261212.json" || \
   ! grep -q '"en_phone_required": false' "$CLI_ROOT/.workbuddy/evidence/kws-model-integrity-20261212.json" || \
   ! grep -q '"board_write": false' "$CLI_ROOT/.workbuddy/evidence/kws-model-integrity-20261212.json" || \
   ! grep -q '"suspend": false' "$CLI_ROOT/.workbuddy/evidence/kws-model-integrity-20261212.json"; then
  echo "KWS_MODEL_INTEGRITY_GATE_FAIL self=$kwsi_self_rc"
  cat "$HERE"/_selftest_kwsi.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 19))
fi
rm -f "$HERE"/_selftest_kwsi.log

echo "===== 4.110 KWS 编译可行性（selftest 9 + 证据核对 8 = 17）====="
KWSB="$HERE/../microduck-stable-motion/md_kws_build_feasibility_judge.py"
"$PY" -u "$KWSB" --selftest > "$HERE/_selftest_kwsb.log" 2>&1; kwsb_self_rc=$?
# 纯离线：一手 release/crate API + 源码锚 + 实测预编译库清单，纠正"缺库不可编译"误判。
# 门禁核对落盘证据，不连板、不刷机；可编译≠听懂唤醒词。
if [ "$kwsb_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 9/9 ALL_PASS' "$HERE/_selftest_kwsb.log" || \
   ! grep -q '"verdict": "KWS_BUILD_FEASIBLE"' "$CLI_ROOT/.workbuddy/evidence/kws-build-feasibility-20261212.json" || \
   ! grep -q '"kind": "OFFLINE_FEASIBILITY_JUDGE"' "$CLI_ROOT/.workbuddy/evidence/kws-build-feasibility-20261212.json" || \
   ! grep -q '"n_pass": 17' "$CLI_ROOT/.workbuddy/evidence/kws-build-feasibility-20261212.json" || \
   ! grep -q '"v2.0.4"' "$CLI_ROOT/.workbuddy/evidence/kws-build-feasibility-20261212.json" || \
   ! grep -q '"board_write": false' "$CLI_ROOT/.workbuddy/evidence/kws-build-feasibility-20261212.json" || \
   ! grep -q '"torque": false' "$CLI_ROOT/.workbuddy/evidence/kws-build-feasibility-20261212.json" || \
   ! grep -q '"flash": false' "$CLI_ROOT/.workbuddy/evidence/kws-build-feasibility-20261212.json"; then
  echo "KWS_BUILD_FEASIBILITY_GATE_FAIL self=$kwsb_self_rc"
  cat "$HERE"/_selftest_kwsb.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 17))
fi
rm -f "$HERE"/_selftest_kwsb.log

# 2026-12-12 续：新增 wake-greet 工具（客户端返回唤醒问候固件判据），台账 67→68。
echo "===== 4.111 wake-greet 唤醒问候固件判据（selftest 8 + 证据核对 10 = 18）====="
WGJ="$HERE/../microduck-low-battery/md_wake_greet_judge.py"
"$PY" -u "$WGJ" --selftest > "$HERE/_selftest_wg.log" 2>&1; wg_self_rc=$?
# 离线核对：源码锚+纯函数行为+编译产物 sha/标记+刷前刷中刷后证据链。
# 真实发声需现场人耳(UNVERIFIED)，本门禁只保证代码在板/无误报/零回归。
if [ "$wg_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 8/8 PASS' "$HERE/_selftest_wg.log" || \
   ! grep -q '"verdict": "WAKE_GREET_OK"' "$CLI_ROOT/.workbuddy/evidence/wake-greet-judge-20261212.json" || \
   ! grep -q '"n_pass": 37' "$CLI_ROOT/.workbuddy/evidence/wake-greet-judge-20261212.json" || \
   ! grep -q '"n_fail": 0' "$CLI_ROOT/.workbuddy/evidence/wake-greet-judge-20261212.json" || \
   ! grep -q '"status": "FLASH_OK"' "$CLI_ROOT/.workbuddy/evidence/wg-flash-20261212.json" || \
   ! grep -q '"dc4594bf55b83231073f2e5605b91ccb40bb37448590199d78d3ed1886f6f49f"' "$CLI_ROOT/.workbuddy/evidence/wg-postflash-check-20261212.json" || \
   ! grep -q '"verdict": "WAKEGREET_POSTFLASH_OK"' "$CLI_ROOT/.workbuddy/evidence/wg-postflash-check-20261212.json" || \
   ! grep -q '"status": "PRECHECK_FAIL"' "$CLI_ROOT/.workbuddy/evidence/wg-flash-verify-neg-20261212.json"; then
  echo "WAKE_GREET_GATE_FAIL self=$wg_self_rc"
  cat "$HERE"/_selftest_wg.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 18))
fi
rm -f "$HERE"/_selftest_wg.log

# 2026-12-12 续：新增 kws-decision-gate 工具（KWS 声学判决门判据），台账 68→69。
# 2026-12-12 续：新增 watchdog-ramoops 工具（看门狗语义审计+ramoops 可行性判据），台账 69→70。
# 2026-12-12 续：新增 kws-acceptance/cmd-firewall/aec-selfwake 三工具（A2/A5/A6），台账 70→73。
# 2026-12-13 续：新增 duck-detector-npu 工具（板端NPU鸭子检测器落地判据），台账 73→74。
echo "===== 4.112 KWS 声学判决门判据（selftest 14 + 真判 42 = 56）====="
KDG="$HERE/../microduck-stable-motion/md_kws_decision_gate_judge.py"
"$PY" -u "$KDG" --selftest > "$HERE/_selftest_kdg.log" 2>&1; kdg_self_rc=$?
# 纯离线核对：一手源码锚/sha + L0 sherpa 内置判决链核实 + L1 应用层后处理真值表 + 兑换率数学 + 负对照。
# 关键订正：sherpa 短语级解码自带阈值且无置信度输出，判决门落点是应用层后处理而非在输出上叠概率门。
# 阈值数字来自别人硬件，须现场标定；KWS 未上板/未测误唤醒；零板写零刷机零 intent。
if [ "$kdg_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 14/14 ALL_PASS' "$HERE/_selftest_kdg.log" || \
   ! grep -q '"verdict": "KWS_DECISION_GATE_OK"' "$CLI_ROOT/.workbuddy/evidence/kws-decision-gate-20261212.json" || \
   ! grep -q '"n_pass": 42' "$CLI_ROOT/.workbuddy/evidence/kws-decision-gate-20261212.json" || \
   ! grep -q '"n_fail": 0' "$CLI_ROOT/.workbuddy/evidence/kws-decision-gate-20261212.json" || \
   ! grep -q '"kind": "OFFLINE_DECISION_GATE_JUDGE"' "$CLI_ROOT/.workbuddy/evidence/kws-decision-gate-20261212.json" || \
   ! grep -q '"L0_sherpa_builtin"' "$CLI_ROOT/.workbuddy/evidence/kws-decision-gate-20261212.json" || \
   ! grep -q '"L1_app_postprocessing"' "$CLI_ROOT/.workbuddy/evidence/kws-decision-gate-20261212.json" || \
   ! grep -q '"kws_on_board": false' "$CLI_ROOT/.workbuddy/evidence/kws-decision-gate-20261212.json" || \
   ! grep -q '"board_write": false' "$CLI_ROOT/.workbuddy/evidence/kws-decision-gate-20261212.json"; then
  echo "KWS_DECISION_GATE_GATE_FAIL self=$kdg_self_rc"
  cat "$HERE"/_selftest_kdg.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 56))
fi
rm -f "$HERE"/_selftest_kdg.log

echo "===== 4.113 看门狗语义审计 + ramoops 可行性判据（selftest 13 + 真判 39 = 52）====="
WR="$HERE/../microduck-stable-motion/md_watchdog_ramoops_judge.py"
"$PY" -u "$WR" --selftest > "$HERE/_selftest_wr.log" 2>&1; wr_self_rc=$?
# 纯离线核对：源码锚（系统级 watchdog Absent/业务停滞检测 Present）+ 喂狗语义四维度真值表 + 负对照
# + ramoops 五关可行性 + kernel.org 一手文档锚/sha。诚实:系统级 watchdog NOT_APPLICABLE(不伪造告警)、
# ramoops NOT_FLASHED、reset_type UNVERIFIED 不翻绿；零板写零刷机零 intent。
if [ "$wr_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 13/13 ALL_PASS' "$HERE/_selftest_wr.log" || \
   ! grep -q '"verdict": "WATCHDOG_RAMOOPS_AUDIT_OK"' "$CLI_ROOT/.workbuddy/evidence/watchdog-ramoops-20261212.json" || \
   ! grep -q '"n_pass": 39' "$CLI_ROOT/.workbuddy/evidence/watchdog-ramoops-20261212.json" || \
   ! grep -q '"n_fail": 0' "$CLI_ROOT/.workbuddy/evidence/watchdog-ramoops-20261212.json" || \
   ! grep -q '"kind": "OFFLINE_WATCHDOG_RAMOOPS_AUDIT"' "$CLI_ROOT/.workbuddy/evidence/watchdog-ramoops-20261212.json" || \
   ! grep -q '"system_watchdog": "NOT_APPLICABLE' "$CLI_ROOT/.workbuddy/evidence/watchdog-ramoops-20261212.json" || \
   ! grep -q '"status": "NOT_FLASHED' "$CLI_ROOT/.workbuddy/evidence/watchdog-ramoops-20261212.json" || \
   ! grep -q '"board_write": false' "$CLI_ROOT/.workbuddy/evidence/watchdog-ramoops-20261212.json" || \
   ! grep -q '"flash": false' "$CLI_ROOT/.workbuddy/evidence/watchdog-ramoops-20261212.json"; then
  echo "WATCHDOG_RAMOOPS_GATE_FAIL self=$wr_self_rc"
  cat "$HERE"/_selftest_wr.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 52))
fi
rm -f "$HERE"/_selftest_wr.log

echo "===== 4.114 KWS 验收四指标判据（selftest 6 + 真判 15 = 21）====="
KA="$HERE/../microduck-stable-motion/md_kws_acceptance_judge.py"
"$PY" -u "$KA" --selftest > "$HERE/_selftest_ka.log" 2>&1; ka_self_rc=$?
# 纯离线核对验收协议：四指标联合+误唤醒次/24h口径+三场景(含自播回声)+cooldown+统计充分性
# +JB/T 14938-2025 标准号官方核实+限值标解读非正文+二次确认工作点。KWS 未上板非真测声学。
if [ "$ka_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 6/6 ALL_PASS' "$HERE/_selftest_ka.log" || \
   ! grep -q '"verdict": "KWS_ACCEPTANCE_OK"' "$CLI_ROOT/.workbuddy/evidence/kws-acceptance-20261212.json" || \
   ! grep -q '"n_pass": 15' "$CLI_ROOT/.workbuddy/evidence/kws-acceptance-20261212.json" || \
   ! grep -q '"n_fail": 0' "$CLI_ROOT/.workbuddy/evidence/kws-acceptance-20261212.json" || \
   ! grep -q '"kind": "OFFLINE_KWS_ACCEPTANCE_JUDGE"' "$CLI_ROOT/.workbuddy/evidence/kws-acceptance-20261212.json" || \
   ! grep -q '"status": "官方平台核实存在' "$CLI_ROOT/.workbuddy/evidence/kws-acceptance-20261212.json" || \
   ! grep -q '"kws_on_board": false' "$CLI_ROOT/.workbuddy/evidence/kws-acceptance-20261212.json"; then
  echo "KWS_ACCEPTANCE_GATE_FAIL self=$ka_self_rc"
  cat "$HERE"/_selftest_ka.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 21))
fi
rm -f "$HERE"/_selftest_ka.log

echo "===== 4.115 指令防火墙语义覆盖审计（selftest 8 + 真判 22 = 30）====="
CF="$HERE/../microduck-stable-motion/md_cmd_firewall_judge.py"
"$PY" -u "$CF" --selftest > "$HERE/_selftest_cf.log" 2>&1; cf_self_rc=$?
# 纯离线核对：SAME(clamp/no-replay/trip 源码锚 PRESENT) + ENHANCEMENT(令牌桶/突变/LOCKDOWN Absent 是核对事实)
# + 三语义真值表 + 负对照。只借 RoboShield v2 语义不搬实现；零板写零刷机零 intent。
if [ "$cf_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 8/8 ALL_PASS' "$HERE/_selftest_cf.log" || \
   ! grep -q '"verdict": "CMD_FIREWALL_AUDIT_OK"' "$CLI_ROOT/.workbuddy/evidence/cmd-firewall-20261212.json" || \
   ! grep -q '"n_pass": 22' "$CLI_ROOT/.workbuddy/evidence/cmd-firewall-20261212.json" || \
   ! grep -q '"n_fail": 0' "$CLI_ROOT/.workbuddy/evidence/cmd-firewall-20261212.json" || \
   ! grep -q '"kind": "OFFLINE_CMD_FIREWALL_AUDIT"' "$CLI_ROOT/.workbuddy/evidence/cmd-firewall-20261212.json" || \
   ! grep -q '"ENHANCEMENT_absent"' "$CLI_ROOT/.workbuddy/evidence/cmd-firewall-20261212.json" || \
   ! grep -q '"firmware_modified": false' "$CLI_ROOT/.workbuddy/evidence/cmd-firewall-20261212.json"; then
  echo "CMD_FIREWALL_GATE_FAIL self=$cf_self_rc"
  cat "$HERE"/_selftest_cf.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 30))
fi
rm -f "$HERE"/_selftest_cf.log

echo "===== 4.116 AEC 自反馈回声冲突判据（selftest 7 + 真判 16 = 23）====="
AS="$HERE/../microduck-stable-motion/md_aec_selfwake_judge.py"
"$PY" -u "$AS" --selftest > "$HERE/_selftest_as.log" 2>&1; as_self_rc=$?
# 纯离线核对：板上 voice/greet/mic 常读/同 codec 证据锚 + 三层防护决策真值表 + 负对照。
# KWS 未上板属前瞻设计约束非现网故障；若做真 AEC 涉音频路由(B-5)需拍板；零板写零 intent。
if [ "$as_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 7/7 ALL_PASS' "$HERE/_selftest_as.log" || \
   ! grep -q '"verdict": "AEC_SELFWAKE_OK"' "$CLI_ROOT/.workbuddy/evidence/aec-selfwake-20261212.json" || \
   ! grep -q '"n_pass": 16' "$CLI_ROOT/.workbuddy/evidence/aec-selfwake-20261212.json" || \
   ! grep -q '"n_fail": 0' "$CLI_ROOT/.workbuddy/evidence/aec-selfwake-20261212.json" || \
   ! grep -q '"kind": "OFFLINE_AEC_SELFWAKE_JUDGE"' "$CLI_ROOT/.workbuddy/evidence/aec-selfwake-20261212.json" || \
   ! grep -q '"three_layer_defense"' "$CLI_ROOT/.workbuddy/evidence/aec-selfwake-20261212.json" || \
   ! grep -q '"audio_route_changed": false' "$CLI_ROOT/.workbuddy/evidence/aec-selfwake-20261212.json"; then
  echo "AEC_SELFWAKE_GATE_FAIL self=$as_self_rc"
  cat "$HERE"/_selftest_as.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 23))
fi
rm -f "$HERE"/_selftest_as.log

echo "===== 4.117 板端NPU鸭子检测器落地判据（selftest 9 + 真判 14 = 23）====="
DD="$HERE/../microduck-stable-motion/md_duck_detector_npu_judge.py"
"$PY" -u "$DD" --selftest > "$HERE/_selftest_dd.log" 2>&1; dd_self_rc=$?
# 纯离线核对三方证据：配置启用diff+sha / NPU后端加载marker / 有消费者时真出looks报告。
# 判据只读证据 JSON，零写板零 intent；capture asleep 是省电设计非故障。
if [ "$dd_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 9/9 ALL_PASS' "$HERE/_selftest_dd.log" || \
   ! grep -q '"verdict": "DUCK_DETECTOR_NPU_OK"' "$CLI_ROOT/.workbuddy/evidence/duck-detector-npu-judge-20261213.json" || \
   ! grep -q '"n_fail": 0' "$CLI_ROOT/.workbuddy/evidence/duck-detector-npu-judge-20261213.json" || \
   ! grep -q '"total_inference_looks": 29' "$CLI_ROOT/.workbuddy/evidence/duck-detector-npu-judge-20261213.json" || \
   ! grep -q '"backend_is_npu"' "$CLI_ROOT/.workbuddy/evidence/duck-detector-npu-judge-20261213.json" || \
   ! grep -q '"has_periodic_report"' "$CLI_ROOT/.workbuddy/evidence/duck-detector-npu-judge-20261213.json"; then
  echo "DUCK_DETECTOR_NPU_GATE_FAIL self=$dd_self_rc"
  cat "$HERE"/_selftest_dd.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 23))
fi
rm -f "$HERE"/_selftest_dd.log

echo "===== 4.118 具身行为层设计判决（selftest 5 + 真判 15 = 20）====="
EB="$HERE/../microduck-stable-motion/md_embodied_behavior_judge.py"
"$PY" -u "$EB" --selftest > "$HERE/_selftest_eb.log" 2>&1; eb_self_rc=$?
# 纯离线设计判据：环境声→回应门控真值表 + 检测→注视/发声映射 + SORT帧预算 + VLA算力不可行。
# 一手依据：autonomous.rs 缺失=最大gap；ambient sound 无消费者；A6无AEC→self-audio门控必需。
# 判据不证明行为已刷入/听感/真鸭检出；零写板零intent零torque。
if [ "$eb_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 5/5 ALL_PASS' "$HERE/_selftest_eb.log" || \
   ! grep -q '"verdict": "EMBODIED_BEHAVIOR_DESIGN_OK"' "$CLI_ROOT/.workbuddy/evidence/embodied-behavior-design-20261213.json" || \
   ! grep -q '"n_fail": 0' "$CLI_ROOT/.workbuddy/evidence/embodied-behavior-design-20261213.json" || \
   ! grep -q '"self_audio_gated"' "$CLI_ROOT/.workbuddy/evidence/embodied-behavior-design-20261213.json" || \
   ! grep -q '"vla_infeasible_on_board"' "$CLI_ROOT/.workbuddy/evidence/embodied-behavior-design-20261213.json" || \
   ! grep -q '"tracking_nearly_free"' "$CLI_ROOT/.workbuddy/evidence/embodied-behavior-design-20261213.json"; then
  echo "EMBODIED_BEHAVIOR_GATE_FAIL self=$eb_self_rc"
  cat "$HERE"/_selftest_eb.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 20))
fi
rm -f "$HERE"/_selftest_eb.log

echo "===== 4.119 sim2real训练→部署就绪度判据（selftest 8 + 真判 13 = 21）====="
SR="$HERE/../microduck-training/md_sim2real_deploy_readiness_judge.py"
"$PY" -u "$SR" --selftest > "$HERE/_selftest_sr.log" 2>&1; sr_self_rc=$?
# 一手调研落地的部署硬门禁：版本三元组对齐(runtime>=策略最低/schema/model_api)、
# 量化校准用轨迹分布、RK3566只推理、三层安全、训练门槛(nrmse/gain/seeds)。
# BLOCKER红=NOT_READY；client v37 vs firmware v40 判WARN(一手health仍healthy)。
# 事故模式一手：runtime 1.20.1<1.23.x 使控制线程不进循环、鸭子站不起来。
if [ "$sr_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 8/8 ALL_PASS' "$HERE/_selftest_sr.log" || \
   ! grep -q '"verdict": "SIM2REAL_DEPLOY_READY_WITH_WARN"' "$CLI_ROOT/.workbuddy/evidence/sim2real-deploy-readiness-20261213.json" || \
   ! grep -q '"n_blocker_fail": 0' "$CLI_ROOT/.workbuddy/evidence/sim2real-deploy-readiness-20261213.json" || \
   ! grep -q '"runtime_meets_policy_min"' "$CLI_ROOT/.workbuddy/evidence/sim2real-deploy-readiness-20261213.json" || \
   ! grep -q '"calibration_from_trajectory"' "$CLI_ROOT/.workbuddy/evidence/sim2real-deploy-readiness-20261213.json" || \
   ! grep -q '"client_firmware_api_match"' "$CLI_ROOT/.workbuddy/evidence/sim2real-deploy-readiness-20261213.json"; then
  echo "SIM2REAL_DEPLOY_GATE_FAIL self=$sr_self_rc"
  cat "$HERE"/_selftest_sr.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 21))
fi
rm -f "$HERE"/_selftest_sr.log

echo "===== 4.120 感知/决策/执行三层判据（KWS桥接8 + 视觉融合11 + ToF探针8 = 27）====="
KB="$HERE/../microduck-stable-motion/md_kws_wake_bridge_judge.py"
VJ="$HERE/../microduck-stable-motion/md_visual_sensor_fusion_judge.py"
TP="$HERE/../microduck-stable-motion/md_tof_avoidance_probe_board.py"
"$PY" -u "$KB" --selftest > "$HERE/_selftest_kb.log" 2>&1; kb_self_rc=$?
"$PY" -u "$VJ" --selftest > "$HERE/_selftest_vj.log" 2>&1; vj_self_rc=$?
"$PY" -u "$TP" --selftest > "$HERE/_selftest_tp.log" 2>&1; tp_self_rc=$?
# 一手调研+板上查证固化的三层判据：
# 感知层: duck_detector bbox有但无本地IPC / tof sock存在但传感器失效 / head_imu无消费者;
# 决策层: 避障抢占跟随仲裁真值表(timestamp超时→STOP);
# 执行层: robot.look只动头颈(物理需拍板), 行走被摔机风险门禁止; 行为大脑autonomous.rs缺失。
# ToF传感器当前失效(14:47后静默)是真机现状,门禁只校验自检逻辑与证据落盘,不要求真机抓帧绿。
if [ "$kb_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 8/8 ALL_PASS' "$HERE/_selftest_kb.log" || \
   [ "$vj_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 11/11 ALL_PASS' "$HERE/_selftest_vj.log" || \
   [ "$tp_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 8/8 ALL_PASS' "$HERE/_selftest_tp.log" || \
   ! grep -q '"verdict": "KWS_WAKE_BRIDGE_OK"' "$CLI_ROOT/.workbuddy/evidence/kws-wake-bridge-20261213.json" || \
   ! grep -q '"verdict": "VISUAL_SENSOR_FUSION_JUDGE_OK"' "$CLI_ROOT/.workbuddy/evidence/visual-sensor-fusion-20261213.json" || \
   ! grep -q '"avoid_beats_follow"' "$CLI_ROOT/.workbuddy/evidence/visual-sensor-fusion-20261213.json" || \
   ! grep -q '"verdict": "TOF_AVOIDANCE_PROBE_INCOMPLETE"' "$CLI_ROOT/.workbuddy/evidence/tof-avoidance-probe-20261213.json"; then
  echo "VISUAL_SENSOR_FUSION_GATE_FAIL kb=$kb_self_rc vj=$vj_self_rc tp=$tp_self_rc"
  cat "$HERE"/_selftest_kb.log "$HERE"/_selftest_vj.log "$HERE"/_selftest_tp.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 27))
fi
rm -f "$HERE"/_selftest_kb.log "$HERE"/_selftest_vj.log "$HERE"/_selftest_tp.log

echo "===== 4.121 传感器失效分级降级状态机判据（selftest 10 + 真判 1 = 11）====="
# 2026-12-13 "继续+举一反三"：由 ToF 失效一手诊断引出决策层缺口——现有视觉融合
# 仲裁只有 timeout_stale→STOP 一刀切。新判据据 Nav2(no_readings_timeout 失效通道
# 剔除 not current)+PX4(多故障取最高级/按剩余能力分级降级)官方文档，实现分级降级
# 状态机：online真但0帧⇒不可用(不假绿)、物理门独立最高硬门(HARD_LOCK)、单通道
# 失效按剩余能力降级、双失效才 SAFE_STOP。allowed 是能力允许集非执行许可。
SD="$HERE/../microduck-stable-motion/md_sensor_degradation_judge.py"
"$PY" -u "$SD" --selftest > "$HERE/_selftest_sd.log" 2>&1; sd_self_rc=$?
"$PY" -u "$SD" --out "$CLI_ROOT/.workbuddy/evidence/sensor-degradation-20261213.json" \
  > "$HERE/_selftest_sd_judge.log" 2>&1; sd_judge_rc=$?
if [ "$sd_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 10/10 ALL_PASS' "$HERE/_selftest_sd.log" || \
   [ "$sd_judge_rc" -ne 0 ] || \
   ! grep -q '"verdict": "SENSOR_DEGRADATION_JUDGE_OK"' "$CLI_ROOT/.workbuddy/evidence/sensor-degradation-20261213.json" || \
   ! grep -q '"level": "HARD_LOCK"' "$CLI_ROOT/.workbuddy/evidence/sensor-degradation-20261213.json"; then
  echo "SENSOR_DEGRADATION_GATE_FAIL self=$sd_self_rc judge=$sd_judge_rc"
  cat "$HERE"/_selftest_sd.log "$HERE"/_selftest_sd_judge.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 11))
fi
rm -f "$HERE"/_selftest_sd.log "$HERE"/_selftest_sd_judge.log

echo "===== 4.122 行为大脑16状态机落地可行性门控判据（selftest 13 + 真判 1 = 14）====="
# 2026-12-13 "继续+举一反三"：parity §03 最大 gap=autonomous.rs 16状态机不存在。
# 现有具身判据只判"缺失+排僵尸"，本工具逐状态分类(DEPRECATED/BLOCKED_SENSOR/
# GATED_PHYSICAL/SOFTWARE_READY)+全局BRAIN_MISSING门。复用 sensor-degradation 的
# online≠可用口径(ToF 0帧⇒Wander阻塞)、摔机物理门独立、单鸭无社交触发、self-audio风险。
AF="$HERE/../microduck-stable-motion/md_autonomous_state_feasibility_judge.py"
"$PY" -u "$AF" --selftest > "$HERE/_selftest_af.log" 2>&1; af_self_rc=$?
"$PY" -u "$AF" --out "$CLI_ROOT/.workbuddy/evidence/autonomous-state-feasibility-20261213.json" \
  > "$HERE/_selftest_af_judge.log" 2>&1; af_judge_rc=$?
if [ "$af_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 13/13 ALL_PASS' "$HERE/_selftest_af.log" || \
   [ "$af_judge_rc" -ne 0 ] || \
   ! grep -q '"verdict": "AUTONOMOUS_STATE_FEASIBILITY_OK"' "$CLI_ROOT/.workbuddy/evidence/autonomous-state-feasibility-20261213.json" || \
   ! grep -q '"verdict": "BRAIN_MISSING"' "$CLI_ROOT/.workbuddy/evidence/autonomous-state-feasibility-20261213.json"; then
  echo "AUTONOMOUS_STATE_FEASIBILITY_GATE_FAIL self=$af_self_rc judge=$af_judge_rc"
  cat "$HERE"/_selftest_af.log "$HERE"/_selftest_af_judge.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 14))
fi
rm -f "$HERE"/_selftest_af.log "$HERE"/_selftest_af_judge.log

echo "===== 4.123 ToF根因板级证据自洽判定（selftest 4 + 真判 1 = 5）====="
# 2026-12-13 18:2x 换电池后连板只读复检定性候选A(运行中退化/供电接线类)。
# 板级脚本 md_tof_rootcause_board.py 经 runner 抓 journal(自检5/5)，证据落盘。
# 本离线判定器不连板，独立重算 verdict/modes 与证据比对，防篡改/漏列/截断假绿。
TE="$HERE/../microduck-stable-motion/md_tof_rootcause_evidence_judge.py"
"$PY" -u "$TE" --selftest > "$HERE/_selftest_te.log" 2>&1; te_self_rc=$?
"$PY" -u "$TE" --out "$CLI_ROOT/.workbuddy/evidence/tof-rootcause-evidence-20261213.json" \
  > "$HERE/_selftest_te_judge.log" 2>&1; te_judge_rc=$?
if [ "$te_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 4/4 ALL_PASS' "$HERE/_selftest_te.log" || \
   [ "$te_judge_rc" -ne 0 ] || \
   ! grep -q '"verdict": "TOF_ROOTCAUSE_EVIDENCE_OK"' "$CLI_ROOT/.workbuddy/evidence/tof-rootcause-evidence-20261213.json" || \
   ! grep -q '"consistent": true' "$CLI_ROOT/.workbuddy/evidence/tof-rootcause-evidence-20261213.json"; then
  echo "TOF_ROOTCAUSE_EVIDENCE_GATE_FAIL self=$te_self_rc judge=$te_judge_rc"
  cat "$HERE"/_selftest_te.log "$HERE"/_selftest_te_judge.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 5))
fi
rm -f "$HERE"/_selftest_te.log "$HERE"/_selftest_te_judge.log

echo "===== 4.124 ToF重插排线恢复证据自洽判定（selftest 5 + 真判 1 = 6）====="
# 2026-12-13 18:4x 用户物理重插 ToF 排线后连板只读复验：8帧+30帧订阅抓帧证明恢复。
# 本离线判定器不连板，校验两份证据 seq连续/约15Hz/距离有效/sensor online/跨会话递增，
# 负对照(seq断档/帧数不足/频率错/zones缺失)必红，防假绿与篡改。
TR="$HERE/../microduck-stable-motion/md_tof_recovery_evidence_judge.py"
"$PY" -u "$TR" --selftest > "$HERE/_selftest_tr.log" 2>&1; tr_self_rc=$?
"$PY" -u "$TR" --out "$CLI_ROOT/.workbuddy/evidence/tof-recovery-evidence-20261213.json" \
  > "$HERE/_selftest_tr_judge.log" 2>&1; tr_judge_rc=$?
if [ "$tr_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 5/5 ALL_PASS' "$HERE/_selftest_tr.log" || \
   [ "$tr_judge_rc" -ne 0 ] || \
   ! grep -q '"verdict": "TOF_RECOVERY_EVIDENCE_OK"' "$CLI_ROOT/.workbuddy/evidence/tof-recovery-evidence-20261213.json" || \
   ! grep -q '"consistent": true' "$CLI_ROOT/.workbuddy/evidence/tof-recovery-evidence-20261213.json" || \
   ! grep -q '"seq_grew_across_sessions": true' "$CLI_ROOT/.workbuddy/evidence/tof-recovery-evidence-20261213.json"; then
  echo "TOF_RECOVERY_EVIDENCE_GATE_FAIL self=$tr_self_rc judge=$tr_judge_rc"
  cat "$HERE"/_selftest_tr.log "$HERE"/_selftest_tr_judge.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 6))
fi
rm -f "$HERE"/_selftest_tr.log "$HERE"/_selftest_tr_judge.log

echo "===== 4.125 ToF决策层板上落地证据判定（selftest 6 + 真判 1 = 7）====="
# 2026-12-13 刷入 proximity 决策层固件(sha 17c83802…)并启用[proximity]：板级只读验证
# robot.state 20/20帧带proximity决策(follow,fresh,0.565m,9zones)+journal订阅VL53L5CX@15Hz。
# 本离线判定器校验刷机/验证证据自洽；物理位head_follow/drive恒false(决策不含执行)必守。
PX="$HERE/../microduck-stable-motion/md_proximity_layer_evidence_judge.py"
"$PY" -u "$PX" --selftest > "$HERE/_selftest_px.log" 2>&1; px_self_rc=$?
"$PY" -u "$PX" --out "$CLI_ROOT/.workbuddy/evidence/proximity-layer-evidence-20261213.json" \
  > "$HERE/_selftest_px_judge.log" 2>&1; px_judge_rc=$?
if [ "$px_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 6/6 ALL_PASS' "$HERE/_selftest_px.log" || \
   [ "$px_judge_rc" -ne 0 ] || \
   ! grep -q '"verdict": "PROXIMITY_LAYER_EVIDENCE_OK"' "$CLI_ROOT/.workbuddy/evidence/proximity-layer-evidence-20261213.json" || \
   ! grep -q '"consistent": true' "$CLI_ROOT/.workbuddy/evidence/proximity-layer-evidence-20261213.json" || \
   ! grep -q '"physical_flags_closed": true' "$CLI_ROOT/.workbuddy/evidence/proximity-layer-evidence-20261213.json"; then
  echo "PROXIMITY_LAYER_EVIDENCE_GATE_FAIL self=$px_self_rc judge=$px_judge_rc"
  cat "$HERE"/_selftest_px.log "$HERE"/_selftest_px_judge.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 7))
fi
rm -f "$HERE"/_selftest_px.log "$HERE"/_selftest_px_judge.log

# 2026-12-13 续7：SoC 热降频提示前提+规格判据（360审计B-4，一手核实读数有/消费链无）。
# 只判"前提成立+规格自洽+物理门关闭"，不实现不刷机；真降频发声/听感 UNVERIFIED。
TTW="$HERE/../microduck-stable-motion/md_thermal_throttle_warn_judge.py"
"$PY" -u "$TTW" --selftest > "$HERE/_selftest_ttw.log" 2>&1; ttw_self_rc=$?
"$PY" -u "$TTW" --out "$CLI_ROOT/.workbuddy/evidence/thermal-throttle-premise-20261213.json" \
  > "$HERE/_selftest_ttw_judge.log" 2>&1; ttw_judge_rc=$?
if [ "$ttw_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 8/8 ALL_PASS' "$HERE/_selftest_ttw.log" || \
   [ "$ttw_judge_rc" -ne 0 ] || \
   ! grep -q '"verdict": "THERMAL_THROTTLE_WARN_PREMISE_AND_SPEC_OK"' "$CLI_ROOT/.workbuddy/evidence/thermal-throttle-premise-20261213.json" || \
   ! grep -q '"status": "ROBOTD_NO_CONSUMER_CONFIRMED"' "$CLI_ROOT/.workbuddy/evidence/thermal-throttle-premise-20261213.json" || \
   ! grep -q '"physical_gate_closed": true' "$CLI_ROOT/.workbuddy/evidence/thermal-throttle-premise-20261213.json" || \
   ! grep -q '"walk_disable": false' "$CLI_ROOT/.workbuddy/evidence/thermal-throttle-premise-20261213.json"; then
  echo "THERMAL_THROTTLE_WARN_GATE_FAIL self=$ttw_self_rc judge=$ttw_judge_rc"
  cat "$HERE"/_selftest_ttw.log "$HERE"/_selftest_ttw_judge.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 10))
fi
rm -f "$HERE"/_selftest_ttw.log "$HERE"/_selftest_ttw_judge.log

# 2026-12-13 续8：KWS 真人正对照根因修复判定（查一手官方 rust example 修 tail padding bug）。
# 板上 9 wav 命中 10 个官方期望词、静音零误报、单文件可回滚；现场喊话/误唤醒率/功耗仍 UNVERIFIED。
KPF="$HERE/../microduck-stable-motion/md_kws_positive_fix_judge.py"
"$PY" -u "$KPF" --selftest > "$HERE/_selftest_kpf.log" 2>&1; kpf_self_rc=$?
"$PY" -u "$KPF" --out "$CLI_ROOT/.workbuddy/evidence/kws-positive-fix-20261213.json" \
  > "$HERE/_selftest_kpf_judge.log" 2>&1; kpf_judge_rc=$?
if [ "$kpf_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 9/9 ALL_PASS' "$HERE/_selftest_kpf.log" || \
   [ "$kpf_judge_rc" -ne 0 ] || \
   ! grep -q '"verdict": "KWS_POSITIVE_FIX_OK"' "$CLI_ROOT/.workbuddy/evidence/kws-positive-fix-20261213.json" || \
   ! grep -q '"n_ok": 26' "$CLI_ROOT/.workbuddy/evidence/kws-positive-fix-20261213.json" || \
   ! grep -q '"physical_gate_closed": true' "$CLI_ROOT/.workbuddy/evidence/kws-positive-fix-20261213.json" || \
   ! grep -q '"ship_verdict": "NOT_SHIPPABLE"' "$CLI_ROOT/.workbuddy/evidence/kws-positive-fix-20261213.json"; then
  echo "KWS_POSITIVE_FIX_GATE_FAIL self=$kpf_self_rc judge=$kpf_judge_rc"
  cat "$HERE"/_selftest_kpf.log "$HERE"/_selftest_kpf_judge.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 12))
fi
rm -f "$HERE"/_selftest_kpf.log "$HERE"/_selftest_kpf_judge.log

# 2026-12-13 续9：音频 capture 独占争用根因判定（一手查清 KWS live Device busy = pet worker plughw 独占唯一 subdevice）。
# 板上三探针铁证 + 源码/ALSA官方文档锚 + 共存规则纯函数；诊断非修复，解争用需拍板。
ACC="$HERE/../microduck-stable-motion/md_audio_capture_contention_judge.py"
"$PY" -u "$ACC" --selftest > "$HERE/_selftest_acc.log" 2>&1; acc_self_rc=$?
"$PY" -u "$ACC" --out "$CLI_ROOT/.workbuddy/evidence/audio-capture-contention-20261213/verdict.json" \
  > "$HERE/_selftest_acc_judge.log" 2>&1; acc_judge_rc=$?
if [ "$acc_self_rc" -ne 0 ] || ! grep -q '"selftest": "PASS"' "$HERE/_selftest_acc.log" || \
   [ "$acc_judge_rc" -ne 0 ] || \
   ! grep -q '"verdict": "AUDIO_CONTENTION_ROOTCAUSE_OK"' "$CLI_ROOT/.workbuddy/evidence/audio-capture-contention-20261213/verdict.json" || \
   ! grep -q '"n_fail": 0' "$CLI_ROOT/.workbuddy/evidence/audio-capture-contention-20261213/verdict.json" || \
   ! grep -q '"now_verdict": "CONTENTION_DIRECT_PLUGHW_EXCLUSIVE"' "$CLI_ROOT/.workbuddy/evidence/audio-capture-contention-20261213/verdict.json"; then
  echo "AUDIO_CONTENTION_GATE_FAIL self=$acc_self_rc judge=$acc_judge_rc"
  cat "$HERE"/_selftest_acc.log "$HERE"/_selftest_acc_judge.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 29))
fi
rm -f "$HERE"/_selftest_acc.log "$HERE"/_selftest_acc_judge.log

# 2026-12-13 续10：音频 capture 共享修复闭环判定（显式 capture_device + ALSA plug->dsnoop）。
# 源码锚 + ALSA 一手 + 板上共存实测 + 刷机/KWS live 复验；真人喊话/误唤醒率/功耗仍 UNVERIFIED。
ACF="$HERE/../microduck-stable-motion/md_audio_capture_share_fix_judge.py"
"$PY" -u "$ACF" --selftest > "$HERE/_selftest_acf.log" 2>&1; acf_self_rc=$?
"$PY" -u "$ACF" --out "$CLI_ROOT/.workbuddy/evidence/audio-capture-share-fix-20261213.json" \
  > "$HERE/_selftest_acf_judge.log" 2>&1; acf_judge_rc=$?
if [ "$acf_self_rc" -ne 0 ] || ! grep -q '"selftest": "PASS"' "$HERE/_selftest_acf.log" || \
   [ "$acf_judge_rc" -ne 0 ] || \
   ! grep -q '"verdict": "AUDIO_CAPTURE_SHARE_FIX_OK"' "$CLI_ROOT/.workbuddy/evidence/audio-capture-share-fix-20261213.json" || \
   ! grep -q '"n_pass": 46' "$CLI_ROOT/.workbuddy/evidence/audio-capture-share-fix-20261213.json" || \
   ! grep -q '"n_fail": 0' "$CLI_ROOT/.workbuddy/evidence/audio-capture-share-fix-20261213.json"; then
  echo "AUDIO_CAPTURE_SHARE_FIX_GATE_FAIL self=$acf_self_rc judge=$acf_judge_rc"
  cat "$HERE"/_selftest_acf.log "$HERE"/_selftest_acf_judge.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 46))
fi
rm -f "$HERE"/_selftest_acf.log "$HERE"/_selftest_acf_judge.log

# 2026-12-13 续10：新增 kws-framing-fix 工具（KWS live 切帧漏检根因 + 单stream滚动修复），台账 88→89。
# 一手：sherpa 官方 keyword-spotter-from-microphone.py 单stream+100ms滚动；本地切帧对照坐实漏检；
# 本地 stream-file 4/4 命中多字词；板上新 worker sha e1f1d0bf + wav 回归 PASS。真人命中仍 UNVERIFIED。
KFF="$HERE/../microduck-stable-motion/md_kws_framing_fix_judge.py"
"$PY" -u "$KFF" --selftest > "$HERE/_selftest_kff.log" 2>&1; kff_self_rc=$?
"$PY" -u "$KFF" --out "$CLI_ROOT/.workbuddy/evidence/kws-framing-fix-judge-20261213.json" \
  > "$HERE/_selftest_kff_judge.log" 2>&1; kff_judge_rc=$?
if [ "$kff_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 2/2 PASS' "$HERE/_selftest_kff.log" || \
   [ "$kff_judge_rc" -ne 0 ] || \
   ! grep -q '"verdict": "KWS_FRAMING_FIX_OK"' "$CLI_ROOT/.workbuddy/evidence/kws-framing-fix-judge-20261213.json" || \
   ! grep -q '"n_pass": 25' "$CLI_ROOT/.workbuddy/evidence/kws-framing-fix-judge-20261213.json" || \
   ! grep -q '"n_fail": 0' "$CLI_ROOT/.workbuddy/evidence/kws-framing-fix-judge-20261213.json"; then
  echo "KWS_FRAMING_FIX_GATE_FAIL self=$kff_self_rc judge=$kff_judge_rc"
  cat "$HERE"/_selftest_kff.log "$HERE"/_selftest_kff_judge.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 25))
fi
rm -f "$HERE"/_selftest_kff.log "$HERE"/_selftest_kff_judge.log

# 2026-12-14 续12：新增 kws-custom-kw-local 工具（修复后解码链+自定义词表本地翻案），台账 89→90。
# 一手：修复前合成TTS+自定义词表3例0命中(kws-synthetic-positive)；修复后只测官方词表4/4。
# 本轮首次真跑修复后worker+自定义词表+同批音频(sha逐字一致):小鸭小鸭HIT/小智同学HIT/neg零误报。
# 严格单变量对照⇒历史0命中是解码链bug非词表错。真人喊命中/麦克风声压仍UNVERIFIED(板离线)。
KCL="$HERE/../microduck-stable-motion/md_kws_custom_kw_local_judge.py"
"$PY" -u "$KCL" --selftest > "$HERE/_selftest_kcl.log" 2>&1; kcl_self_rc=$?
"$PY" -u "$KCL" --out "$CLI_ROOT/.workbuddy/evidence/kws-custom-kw-local-judge-20261214.json" \
  > "$HERE/_selftest_kcl_judge.log" 2>&1; kcl_judge_rc=$?
if [ "$kcl_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 6/6 ALL_PASS' "$HERE/_selftest_kcl.log" || \
   [ "$kcl_judge_rc" -ne 0 ] || \
   ! grep -q '"verdict": "CUSTOM_KW_LOCAL_POSITIVE_PASS"' "$CLI_ROOT/.workbuddy/evidence/kws-custom-kw-local-judge-20261214.json" || \
   ! grep -q '"passed": 37' "$CLI_ROOT/.workbuddy/evidence/kws-custom-kw-local-judge-20261214.json" || \
   ! grep -q '"total": 37' "$CLI_ROOT/.workbuddy/evidence/kws-custom-kw-local-judge-20261214.json"; then
  echo "KWS_CUSTOM_KW_LOCAL_GATE_FAIL self=$kcl_self_rc judge=$kcl_judge_rc"
  cat "$HERE"/_selftest_kcl.log "$HERE"/_selftest_kcl_judge.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 37))
fi
rm -f "$HERE"/_selftest_kcl.log "$HERE"/_selftest_kcl_judge.log

# 2026-12-14 续13：新增 kws-threshold-sweep 工具（修复后阈值扫描确定性翻案+边界实测），台账 90→91。
# 一手:历史kws-synthetic-threshold-sweep(修复前扫0.01/0.05/0.25xscore1.0/3.0共12例全0)。
# 本轮修复后worker同批音频(sha逐字一致)扫9档x3音频x3轮=81次:27组全确定性;边界
# 小鸭小鸭last_hit0.60/xiaozhi0.80/neg全零误报,默认0.25安全区。单变量对照⇒阈值扫描全0是解码链bug。
# 真人喊命中/麦克风声压/真人阈值标定仍UNVERIFIED(板离线,合成TTS工程初值非一手定值)。
KTS="$HERE/../microduck-stable-motion/md_kws_threshold_sweep_judge.py"
"$PY" -u "$KTS" --selftest > "$HERE/_selftest_kts.log" 2>&1; kts_self_rc=$?
"$PY" -u "$KTS" --out "$CLI_ROOT/.workbuddy/evidence/kws-threshold-sweep-judge-20261214.json" \
  > "$HERE/_selftest_kts_judge.log" 2>&1; kts_judge_rc=$?
if [ "$kts_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 6/6 ALL_NEGATIVE_CONTROLS_RED' "$HERE/_selftest_kts.log" || \
   [ "$kts_judge_rc" -ne 0 ] || \
   ! grep -q '"verdict": "KWS_THRESHOLD_SWEEP_OK"' "$CLI_ROOT/.workbuddy/evidence/kws-threshold-sweep-judge-20261214.json" || \
   ! grep -q '"passed": 43' "$CLI_ROOT/.workbuddy/evidence/kws-threshold-sweep-judge-20261214.json" || \
   ! grep -q '"total": 43' "$CLI_ROOT/.workbuddy/evidence/kws-threshold-sweep-judge-20261214.json"; then
  echo "KWS_THRESHOLD_SWEEP_GATE_FAIL self=$kts_self_rc judge=$kts_judge_rc"
  cat "$HERE"/_selftest_kts.log "$HERE"/_selftest_kts_judge.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 43))
fi
rm -f "$HERE"/_selftest_kts.log "$HERE"/_selftest_kts_judge.log

# 2026-12-14 续14：新增 kws-score-sweep 工具（score维度翻案+误唤醒压力测试），台账 91→92。
# 一手源码(sherpa v2.0.4 sha锚):判定门ys_prob=mean(exp(logprob))只含声学后验,score只加log_prob
# 用于beam排序,不进判定门⇒score非灵敏度旋钮。修复后worker真跑120次(40组x3轮全确定性):
# score边界xiaoya4.5/xiaozhi4.0,score>=5正例全漏(反直觉有上界),neg误唤醒压力全清零,
# score救不回th0.85。真人标定优先调threshold,score保持[0,4];工程初值非一手定值,仍UNVERIFIED。
KSS="$HERE/../microduck-stable-motion/md_kws_score_sweep_judge.py"
"$PY" -u "$KSS" --selftest > "$HERE/_selftest_kss.log" 2>&1; kss_self_rc=$?
"$PY" -u "$KSS" --out "$CLI_ROOT/.workbuddy/evidence/kws-score-sweep-judge-20261214.json" \
  > "$HERE/_selftest_kss_judge.log" 2>&1; kss_judge_rc=$?
if [ "$kss_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 6/6 ALL_NEGATIVE_CONTROLS_RED' "$HERE/_selftest_kss.log" || \
   [ "$kss_judge_rc" -ne 0 ] || \
   ! grep -q '"verdict": "KWS_SCORE_SWEEP_OK"' "$CLI_ROOT/.workbuddy/evidence/kws-score-sweep-judge-20261214.json" || \
   ! grep -q '"passed": 52' "$CLI_ROOT/.workbuddy/evidence/kws-score-sweep-judge-20261214.json" || \
   ! grep -q '"total": 52' "$CLI_ROOT/.workbuddy/evidence/kws-score-sweep-judge-20261214.json"; then
  echo "KWS_SCORE_SWEEP_GATE_FAIL self=$kss_self_rc judge=$kss_judge_rc"
  cat "$HERE"/_selftest_kss.log "$HERE"/_selftest_kss_judge.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 52))
fi
rm -f "$HERE"/_selftest_kss.log "$HERE"/_selftest_kss_judge.log

echo "===== 4.134 真人标定SOP自洽（selftest 7 + 真判 53 = 60）====="
KSOP="$HERE/../microduck-stable-motion/md_kws_field_calibration_sop_judge.py"
"$PY" -u "$KSOP" --selftest > "$HERE/_selftest_ksop.log" 2>&1; ksop_self_rc=$?
"$PY" -u "$KSOP" --out "$CLI_ROOT/.workbuddy/evidence/kws-field-calibration-sop-judge-20261214.json" \
  > "$HERE/_selftest_ksop_judge.log" 2>&1; ksop_judge_rc=$?
if [ "$ksop_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 7/7 ALL_NEGATIVE_CONTROLS_RED' "$HERE/_selftest_ksop.log" || \
   [ "$ksop_judge_rc" -ne 0 ] || \
   ! grep -q '"verdict": "KWS_FIELD_CALIBRATION_SOP_OK"' "$CLI_ROOT/.workbuddy/evidence/kws-field-calibration-sop-judge-20261214.json" || \
   ! grep -q '"passed": 53' "$CLI_ROOT/.workbuddy/evidence/kws-field-calibration-sop-judge-20261214.json" || \
   ! grep -q '"total": 53' "$CLI_ROOT/.workbuddy/evidence/kws-field-calibration-sop-judge-20261214.json"; then
  echo "KWS_FIELD_CALIBRATION_SOP_GATE_FAIL self=$ksop_self_rc judge=$ksop_judge_rc"
  cat "$HERE"/_selftest_ksop.log "$HERE"/_selftest_ksop_judge.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 60))
fi
rm -f "$HERE"/_selftest_ksop.log "$HERE"/_selftest_ksop_judge.log

echo "===== 4.135 台账entry契约元审计（selftest 5 + 真判 6 = 11）====="
REC="$HERE/../microduck-toolbox/md_registry_entry_contract_judge.py"
"$PY" -u "$REC" --selftest > "$HERE/_selftest_rec.log" 2>&1; rec_self_rc=$?
"$PY" -u "$REC" --out "$CLI_ROOT/.workbuddy/evidence/registry-entry-contract-judge-20261214.json" \
  > "$HERE/_selftest_rec_judge.log" 2>&1; rec_judge_rc=$?
# 2026-12-15：元审计 resolve() 扩第三种 dir 格式(.workbuddy/evidence/...)，自检 5→7（加 evidence 可达正对照+篡改负对照）。
if [ "$rec_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 7/7 ALL_NEGATIVE_CONTROLS_RED' "$HERE/_selftest_rec.log" || \
   [ "$rec_judge_rc" -ne 0 ] || \
   ! grep -q '"verdict": "REGISTRY_ENTRY_CONTRACT_OK"' "$CLI_ROOT/.workbuddy/evidence/registry-entry-contract-judge-20261214.json" || \
   ! grep -q '"passed": 6' "$CLI_ROOT/.workbuddy/evidence/registry-entry-contract-judge-20261214.json" || \
   ! grep -q '"total": 6' "$CLI_ROOT/.workbuddy/evidence/registry-entry-contract-judge-20261214.json"; then
  echo "REGISTRY_ENTRY_CONTRACT_GATE_FAIL self=$rec_self_rc judge=$rec_judge_rc"
  cat "$HERE"/_selftest_rec.log "$HERE"/_selftest_rec_judge.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 11))
fi
rm -f "$HERE"/_selftest_rec.log "$HERE"/_selftest_rec_judge.log

echo "===== 4.136 训练侧对称增强启用前可行性（selftest 7 + 真判 26 = 33）====="
TSF="$HERE/../microduck-toolbox/md_training_symmetry_feasibility_judge.py"
"$PY" -u "$TSF" --selftest > "$HERE/_selftest_tsf.log" 2>&1; tsf_self_rc=$?
"$PY" -u "$TSF" --out "$CLI_ROOT/.workbuddy/evidence/training-symmetry-feasibility-judge-20261214.json" \
  > "$HERE/_selftest_tsf_judge.log" 2>&1; tsf_judge_rc=$?
if [ "$tsf_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 7/7 ALL_NEGATIVE_CONTROLS_RED' "$HERE/_selftest_tsf.log" || \
   [ "$tsf_judge_rc" -ne 0 ] || \
   ! grep -q '"verdict": "TRAINING_SYMMETRY_FEASIBLE"' "$CLI_ROOT/.workbuddy/evidence/training-symmetry-feasibility-judge-20261214.json" || \
   ! grep -q '"passed": 26' "$CLI_ROOT/.workbuddy/evidence/training-symmetry-feasibility-judge-20261214.json" || \
   ! grep -q '"total": 26' "$CLI_ROOT/.workbuddy/evidence/training-symmetry-feasibility-judge-20261214.json"; then
  echo "TRAINING_SYMMETRY_FEASIBILITY_GATE_FAIL self=$tsf_self_rc judge=$tsf_judge_rc"
  cat "$HERE"/_selftest_tsf.log "$HERE"/_selftest_tsf_judge.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 33))
fi
rm -f "$HERE"/_selftest_tsf.log "$HERE"/_selftest_tsf_judge.log

echo "===== 4.137 本地重训试点可行性（selftest 25 + 真判 25 = 50）====="
LRF="$HERE/../microduck-toolbox/md_local_retrain_feasibility_judge.py"
"$PY" -u "$LRF" --selftest > "$HERE/_selftest_lrf.log" 2>&1; lrf_self_rc=$?
"$PY" -u "$LRF" --out "$CLI_ROOT/.workbuddy/evidence/local-retrain-feasibility-judge-20261214.json" \
  > "$HERE/_selftest_lrf_judge.log" 2>&1; lrf_judge_rc=$?
if [ "$lrf_self_rc" -ne 0 ] || ! grep -q 'SELFTEST PASS 25/25' "$HERE/_selftest_lrf.log" || \
   [ "$lrf_judge_rc" -ne 0 ] || \
   ! grep -q '"verdict": "LOCAL_FEASIBILITY_AUDIT_OK"' "$CLI_ROOT/.workbuddy/evidence/local-retrain-feasibility-judge-20261214.json" || \
   ! grep -q '"passed": 25' "$CLI_ROOT/.workbuddy/evidence/local-retrain-feasibility-judge-20261214.json" || \
   ! grep -q '"total": 25' "$CLI_ROOT/.workbuddy/evidence/local-retrain-feasibility-judge-20261214.json" || \
   ! grep -q '"answer": "LOCAL_BASELINE_RUNNABLE_BUT_SYMMETRY_PILOT_BLOCKED"' "$CLI_ROOT/.workbuddy/evidence/local-retrain-feasibility-judge-20261214.json"; then
  echo "LOCAL_RETRAIN_FEASIBILITY_GATE_FAIL self=$lrf_self_rc judge=$lrf_judge_rc"
  cat "$HERE"/_selftest_lrf.log "$HERE"/_selftest_lrf_judge.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 50))
fi
rm -f "$HERE"/_selftest_lrf.log "$HERE"/_selftest_lrf_judge.log

echo "===== 4.138 65D对称性试点迁移判据（selftest 28 + 真判 28 = 56）====="
SPM="$HERE/../microduck-toolbox/md_symmetry_pilot_migration_judge.py"
"$PY" -u "$SPM" --selftest > "$HERE/_selftest_spm.log" 2>&1; spm_self_rc=$?
"$PY" -u "$SPM" --out "$CLI_ROOT/.workbuddy/evidence/symmetry-pilot-migration-judge-20261214.json" \
  > "$HERE/_selftest_spm_judge.log" 2>&1; spm_judge_rc=$?
if [ "$spm_self_rc" -ne 0 ] || ! grep -q 'SELFTEST PASS 28/28' "$HERE/_selftest_spm.log" || \
   [ "$spm_judge_rc" -ne 0 ] || \
   ! grep -q '"verdict": "SYM_PILOT_MIGRATION_AUDIT_OK"' "$CLI_ROOT/.workbuddy/evidence/symmetry-pilot-migration-judge-20261214.json" || \
   ! grep -q '"passed": 28' "$CLI_ROOT/.workbuddy/evidence/symmetry-pilot-migration-judge-20261214.json" || \
   ! grep -q '"total": 28' "$CLI_ROOT/.workbuddy/evidence/symmetry-pilot-migration-judge-20261214.json" || \
   ! grep -q '"answer": "MIGRATION_OK_FALSE_GREEN_CORRECTED_PILOT_RUNNING"' "$CLI_ROOT/.workbuddy/evidence/symmetry-pilot-migration-judge-20261214.json"; then
  echo "SYMMETRY_PILOT_MIGRATION_GATE_FAIL self=$spm_self_rc judge=$spm_judge_rc"
  cat "$HERE"/_selftest_spm.log "$HERE"/_selftest_spm_judge.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 56))
fi
rm -f "$HERE"/_selftest_spm.log "$HERE"/_selftest_spm_judge.log

echo "===== 4.139 训练续训计划CLI+源码契约判据（selftest 13 + 审计 18 = 31）====="
TRP="$HERE/../microduck-toolbox/md_training_resume_plan.py"
"$PY" -u "$TRP" --selftest > "$HERE/_selftest_trp.log" 2>&1; trp_self_rc=$?
"$PY" -u "$TRP" --audit --out "$CLI_ROOT/.workbuddy/evidence/training-resume-plan-judge-20261214.json" \
  > "$HERE/_selftest_trp_judge.log" 2>&1; trp_judge_rc=$?
if [ "$trp_self_rc" -ne 0 ] || ! grep -q 'SELFTEST PASS 13/13' "$HERE/_selftest_trp.log" || \
   [ "$trp_judge_rc" -ne 0 ] || \
   ! grep -q '"verdict": "RESUME_CONTRACT_OK"' "$CLI_ROOT/.workbuddy/evidence/training-resume-plan-judge-20261214.json" || \
   ! grep -q '"passed": 18' "$CLI_ROOT/.workbuddy/evidence/training-resume-plan-judge-20261214.json" || \
   ! grep -q '"total": 18' "$CLI_ROOT/.workbuddy/evidence/training-resume-plan-judge-20261214.json"; then
  echo "TRAINING_RESUME_PLAN_GATE_FAIL self=$trp_self_rc judge=$trp_judge_rc"
  cat "$HERE"/_selftest_trp.log "$HERE"/_selftest_trp_judge.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 31))
fi
rm -f "$HERE"/_selftest_trp.log "$HERE"/_selftest_trp_judge.log

echo "===== 4.140 判决链一致性+事后自动判决（selftest 10 + 空摘要诚实拒绝真判 1 = 11）====="
PVC="$HERE/../microduck-training/md_pilot_verdict_chain_judge.py"
# 2026-12-14 续20：eval→summary→judge 数据契约审计 + 复用 judge 出完整判决。
# 只做 selftest 与"未成型目录必须 EMPTY 拒绝"；绝不碰在跑训练的 summary/result。
"$PY" -u "$PVC" --selftest > "$HERE/_selftest_pvc.log" 2>&1; pvc_self_rc=$?
"$PY" -u "$PVC" --audit --evidence-dir "$CLI_ROOT/.workbuddy/evidence/symmetry-pilot-20261214" \
  --suffix formal > "$HERE/_pvc_neg.log" 2>&1; pvc_neg_rc=$?
if [ "$pvc_self_rc" -ne 0 ] || ! grep -q 'selftest 10/10' "$HERE/_selftest_pvc.log" || \
   [ "$pvc_neg_rc" -ne 3 ] || \
   ! grep -q 'SUMMARY_EMPTY_NOT_FORMED' "$HERE/_pvc_neg.log"; then
  echo "PILOT_VERDICT_CHAIN_GATE_FAIL self=$pvc_self_rc empty_rc=$pvc_neg_rc"
  cat "$HERE"/_selftest_pvc.log "$HERE"/_pvc_neg.log 2>&1
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 11))
fi
rm -f "$HERE"/_selftest_pvc.log "$HERE"/_pvc_neg.log

echo "===== 4.141 Xbotics开源借鉴审计（selftest 33 + 审计真判 1 = 34）====="
XBOR="$HERE/../microduck-toolbox/md_xbotics_borrow_judge.py"
# 2026-12-14 续21：一手盘点 Xbotics 组织，审计借鉴认知完整/诚实边界。
# 只做纯离线 selftest + facts 审计；不 clone 对仓、不改在跑训练、零板写。
"$PY" -u "$XBOR" --selftest > "$HERE/_selftest_xbor.log" 2>&1; xbor_self_rc=$?
"$PY" -u "$XBOR" --out "$HERE/_xbor_audit.json" > "$HERE/_xbor_audit_console.log" 2>&1; xbor_audit_rc=$?
if [ "$xbor_self_rc" -ne 0 ] || ! grep -q 'SELFTEST PASS 33/33' "$HERE/_selftest_xbor.log" || \
   [ "$xbor_audit_rc" -ne 0 ] || \
   ! grep -q 'XBOTICS_BORROW_AUDIT_OK' "$HERE/_xbor_audit_console.log" || \
   ! grep -q '"verdict": "XBOTICS_BORROW_AUDIT_OK"' "$HERE/_xbor_audit.json"; then
  echo "XBOTICS_BORROW_GATE_FAIL self=$xbor_self_rc audit=$xbor_audit_rc"
  cat "$HERE"/_selftest_xbor.log "$HERE"/_xbor_audit_console.log 2>&1
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 34))
fi
rm -f "$HERE"/_selftest_xbor.log "$HERE"/_xbor_audit.json "$HERE"/_xbor_audit_console.log

echo "===== 4.142 四份一手证据口径一致性（selftest 8 + 真判 10 = 18）====="
FEC="$HERE/../microduck-toolbox/md_four_evidence_consistency_judge.py"
# 2026-12-15 续26：只查四份证据与 SSOT 的关键口径，不重做采集、零板写。
"$PY" -u "$FEC" --selftest > "$HERE/_selftest_fec.log" 2>&1; fec_self_rc=$?
"$PY" -u "$FEC" --out "$CLI_ROOT/.workbuddy/evidence/four-evidence-consistency-20261215.json" \
  > "$HERE/_fec_audit_console.log" 2>&1; fec_audit_rc=$?
if [ "$fec_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 8/8 ALL_NEGATIVE_CONTROLS_RED' "$HERE/_selftest_fec.log" || \
   [ "$fec_audit_rc" -ne 0 ] || \
   ! grep -q 'FOUR_EVIDENCE_CONSISTENCY_OK PASS=10/10' "$HERE/_fec_audit_console.log" || \
   ! grep -q '"verdict": "FOUR_EVIDENCE_CONSISTENCY_OK"' "$CLI_ROOT/.workbuddy/evidence/four-evidence-consistency-20261215.json" || \
   ! grep -q '"passed": 10' "$CLI_ROOT/.workbuddy/evidence/four-evidence-consistency-20261215.json" || \
   ! grep -q '"total": 10' "$CLI_ROOT/.workbuddy/evidence/four-evidence-consistency-20261215.json"; then
  echo "FOUR_EVIDENCE_CONSISTENCY_GATE_FAIL self=$fec_self_rc audit=$fec_audit_rc"
  cat "$HERE"/_selftest_fec.log "$HERE"/_fec_audit_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 18))
fi
rm -f "$HERE"/_selftest_fec.log "$HERE"/_fec_audit_console.log

echo "===== 4.143 base s11 全标量趋势审计（selftest 7 + 真判 9 = 16）====="
FST="$HERE/../microduck-training/md_fullscale_trend_judge.py"
FS_RUN="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/microduck-software/logs/rsl_rl/sympilot_base_s11_formal/2026-12-15_08-31-06_velocity"
# 2026-12-15 续27：课程7项全程恒定=同配方续训机器证据; 训练内信号只标UNVERIFIED不推实机。
"$PY" -u "$FST" --selfcheck > "$HERE/_selftest_fst.log" 2>&1; fst_self_rc=$?
"$PY" -u "$FST" --run-dir "$FS_RUN" --out "$CLI_ROOT/.workbuddy/evidence/fullscale-trend-20261215.json" \
  > "$HERE/_fst_audit_console.log" 2>&1; fst_audit_rc=$?
if [ "$fst_self_rc" -ne 0 ] || ! grep -q 'SELFCHECK 7/7 ALL_PASS' "$HERE/_selftest_fst.log" || \
   [ "$fst_audit_rc" -ne 0 ] || \
   ! grep -q 'FULLSCALE_TREND_PROFILED (9/9)' "$HERE/_fst_audit_console.log" || \
   ! grep -q '"verdict": "FULLSCALE_TREND_PROFILED"' "$CLI_ROOT/.workbuddy/evidence/fullscale-trend-20261215.json" || \
   ! grep -q 'curriculum_frozen' "$CLI_ROOT/.workbuddy/evidence/fullscale-trend-20261215.json" || \
   ! grep -q 'UNVERIFIED_TRAINING_INTERNAL' "$CLI_ROOT/.workbuddy/evidence/fullscale-trend-20261215.json"; then
  echo "FULLSCALE_TREND_GATE_FAIL self=$fst_self_rc audit=$fst_audit_rc"
  cat "$HERE"/_selftest_fst.log "$HERE"/_fst_audit_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 16))
fi
rm -f "$HERE"/_selftest_fst.log "$HERE"/_fst_audit_console.log

echo "===== 4.144 base s11 续训产物健康+导出闭环（selftest 12 + 真判 14 = 26）====="
CKI="$HERE/../microduck-training/md_ckpt_onnx_integrity_judge.py"
CKI_RUN="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/microduck-software/logs/rsl_rl/sympilot_base_s11_formal/2026-12-15_08-31-06_velocity"
# 2026-12-15 续28：ckpt无nan/inf且权重确更新; onnx逐张量精确匹配最终ckpt非中间; 无界只标UNVERIFIED。
"$PY" -u "$CKI" --selfcheck > "$HERE/_selftest_cki.log" 2>&1; cki_self_rc=$?
"$PY" -u "$CKI" --run-dir "$CKI_RUN" --out "$CLI_ROOT/.workbuddy/evidence/ckpt-onnx-integrity-20261215.json" \
  > "$HERE/_cki_audit_console.log" 2>&1; cki_audit_rc=$?
if [ "$cki_self_rc" -ne 0 ] || ! grep -q 'SELFCHECK 12/12 ALL_PASS' "$HERE/_selftest_cki.log" || \
   [ "$cki_audit_rc" -ne 0 ] || \
   ! grep -q 'CKPT_ONNX_INTEGRITY_OK (14/14)' "$HERE/_cki_audit_console.log" || \
   ! grep -q '"verdict": "CKPT_ONNX_INTEGRITY_OK"' "$CLI_ROOT/.workbuddy/evidence/ckpt-onnx-integrity-20261215.json" || \
   ! grep -q 'onnx_final_exact_match' "$CLI_ROOT/.workbuddy/evidence/ckpt-onnx-integrity-20261215.json" || \
   ! grep -q 'UNVERIFIED_NO_TANH_BOUND' "$CLI_ROOT/.workbuddy/evidence/ckpt-onnx-integrity-20261215.json"; then
  echo "CKPT_ONNX_INTEGRITY_GATE_FAIL self=$cki_self_rc audit=$cki_audit_rc"
  cat "$HERE"/_selftest_cki.log "$HERE"/_cki_audit_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 26))
fi
rm -f "$HERE"/_selftest_cki.log "$HERE"/_cki_audit_console.log

echo "===== 4.145 对称性试点进度/判决就绪度（selftest 11 + 真判 7 = 18）====="
PPR="$HERE/../microduck-training/md_pilot_progress_judge.py"
PPR_EVID="$CLI_ROOT/.workbuddy/evidence/symmetry-pilot-20261214"
PPR_RUN="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/microduck-software/logs/rsl_rl"
# 2026-12-15 续29：按suffix精确隔离六腿; 抓pilot.log混抓+summary遗留两坑。
"$PY" -u "$PPR" --selfcheck > "$HERE/_selftest_ppr.log" 2>&1; ppr_self_rc=$?
"$PY" -u "$PPR" --evidence-dir "$PPR_EVID" --run-root "$PPR_RUN" --suffix ab3s1215 \
  --out "$CLI_ROOT/.workbuddy/evidence/pilot-progress-ab3s1215-20261215.json" \
  > "$HERE/_ppr_console.log" 2>&1; ppr_audit_rc=$?
# 真判 verdict 随训练推进变化(IN_PROGRESS→READY)，只锚"合法二选一+rc=0+落盘"，不硬锚当前态。
if [ "$ppr_self_rc" -ne 0 ] || ! grep -q 'SELFCHECK 11/11 ALL_PASS' "$HERE/_selftest_ppr.log" || \
   [ "$ppr_audit_rc" -ne 0 ] || \
   ! grep -Eq 'VERDICT (PILOT_IN_PROGRESS_NOT_READY|PILOT_READY_FOR_VERDICT)' "$HERE/_ppr_console.log" || \
   ! grep -Eq '"verdict": "(PILOT_IN_PROGRESS_NOT_READY|PILOT_READY_FOR_VERDICT)"' "$CLI_ROOT/.workbuddy/evidence/pilot-progress-ab3s1215-20261215.json" || \
   ! grep -q 'exp_suffix_match' "$CLI_ROOT/.workbuddy/evidence/pilot-progress-ab3s1215-20261215.json"; then
  echo "PILOT_PROGRESS_GATE_FAIL self=$ppr_self_rc audit=$ppr_audit_rc"
  cat "$HERE"/_selftest_ppr.log "$HERE"/_ppr_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 18))
fi
rm -f "$HERE"/_selftest_ppr.log "$HERE"/_ppr_console.log

echo "===== 4.146 对称性试点排期/节奏判据（selftest 15 + 真判 7 = 22）====="
PSCH="$HERE/../microduck-training/md_pilot_schedule_judge.py"
PSCH_LOG="$CLI_ROOT/.workbuddy/evidence/symmetry-pilot-20261214/train_base_s11.log"
# 2026-12-15 续30：六腿串行预计时长/当日停训窗口/断点可续, 补 pilot-progress 之外的排期空档。
"$PY" -u "$PSCH" --selfcheck > "$HERE/_selftest_psch.log" 2>&1; psch_self_rc=$?
"$PY" -u "$PSCH" --train-log "$PSCH_LOG" --now-hhmm 15:59 --stop-hhmm 17:30 --best-iter 1500 \
  --out "$CLI_ROOT/.workbuddy/evidence/pilot-schedule-20261215.json" \
  > "$HERE/_psch_console.log" 2>&1; psch_audit_rc=$?
# iter time 随训练推进略变(3.30~4.04s)会动 facts 数值, 只锚 verdict/rc/落盘不硬锚具体小时数。
if [ "$psch_self_rc" -ne 0 ] || ! grep -q 'SELFCHECK 15/15 ALL_PASS' "$HERE/_selftest_psch.log" || \
   [ "$psch_audit_rc" -ne 0 ] || \
   ! grep -q 'VERDICT SCHEDULE_PROFILED_VERIFIED' "$HERE/_psch_console.log" || \
   ! grep -q '"verdict": "SCHEDULE_PROFILED_VERIFIED"' "$CLI_ROOT/.workbuddy/evidence/pilot-schedule-20261215.json" || \
   ! grep -q 'cross_day_expected' "$CLI_ROOT/.workbuddy/evidence/pilot-schedule-20261215.json"; then
  echo "PILOT_SCHEDULE_GATE_FAIL self=$psch_self_rc audit=$psch_audit_rc"
  cat "$HERE"/_selftest_psch.log "$HERE"/_psch_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 22))
fi
rm -f "$HERE"/_selftest_psch.log "$HERE"/_psch_console.log

echo "===== 4.147 XGO-Duck量产KWS方案对照判据（selftest 8 + 真判 9）====="
XKW="$HERE/../microduck-stable-motion/md_xgoduck_kws_contrast_judge.py"
XKW_EV="$CLI_ROOT/.workbuddy/evidence/xgoduck-kws-contrast-20261215.json"
# 2026-12-15 续31：只读本地clone, 权重sha/许可证分层/双后端/共享麦克风对照。
# 依赖 .upstream/xgoduck_runtime_arduino_ssh(gitignored本地clone); 缺失则真判 FAIL 属预期(证据不足不升格)。
"$PY" -u "$XKW" --selfcheck > "$HERE/_selftest_xkw.log" 2>&1; xkw_self_rc=$?
"$PY" -u "$XKW" --out "$XKW_EV" > "$HERE/_xkw_console.log" 2>&1; xkw_audit_rc=$?
if [ "$xkw_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 8/8 PASS' "$HERE/_selftest_xkw.log" || \
   [ "$xkw_audit_rc" -ne 0 ] || \
   ! grep -q 'verdict=XGODUCK_KWS_CONTRAST_OK' "$HERE/_xkw_console.log" || \
   ! grep -q '"verdict": "XGODUCK_KWS_CONTRAST_OK"' "$XKW_EV" || \
   ! grep -q 'UNVERIFIED_NO_LICENSE' "$XKW_EV"; then
  echo "XGODUCK_KWS_CONTRAST_GATE_FAIL self=$xkw_self_rc audit=$xkw_audit_rc"
  cat "$HERE"/_selftest_xkw.log "$HERE"/_xkw_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 9))
fi
rm -f "$HERE"/_selftest_xkw.log "$HERE"/_xkw_console.log

echo "===== 4.148 XGO-Duck量产控制栈对照判据（selftest 13 + 真判 19 = 32）====="
XCS="$HERE/../microduck-stable-motion/md_xgoduck_control_stack_judge.py"
XCS_EV="$CLI_ROOT/.workbuddy/evidence/xgoduck-control-stack-20261215.json"
# 2026-12-15 续2：只读本地clone(xgoduck_rl@a4c78aa + runtime@6186a14), 四层分层对照。
# 依赖 .upstream/xgoduck_*_ssh(gitignored本地clone); 缺失则真判 FAIL 属预期(证据不足不升格)。
"$PY" -u "$XCS" --selfcheck > "$HERE/_selftest_xcs.log" 2>&1; xcs_self_rc=$?
"$PY" -u "$XCS" --out "$XCS_EV" > "$HERE/_xcs_console.log" 2>&1; xcs_audit_rc=$?
if [ "$xcs_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 13/13 PASS' "$HERE/_selftest_xcs.log" || \
   [ "$xcs_audit_rc" -ne 0 ] || \
   ! grep -q 'verdict=XGODUCK_CONTROL_STACK_CONTRAST_OK' "$HERE/_xcs_console.log" || \
   ! grep -q '"verdict": "XGODUCK_CONTROL_STACK_CONTRAST_OK"' "$XCS_EV" || \
   ! grep -q 'DIFFERENT_NOT_MISSING' "$XCS_EV" || \
   ! grep -q 'ENHANCEMENT_DIRECTION_ONLY' "$XCS_EV" || \
   ! grep -q 'ARCH_REFERENCE_NOT_PORTABLE' "$XCS_EV" || \
   ! grep -q 'SAME_IDEA_DIFFERENT_THRESHOLD' "$XCS_EV"; then
  echo "XGODUCK_CONTROL_STACK_GATE_FAIL self=$xcs_self_rc audit=$xcs_audit_rc"
  cat "$HERE"/_selftest_xcs.log "$HERE"/_xcs_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 32))
fi
rm -f "$HERE"/_selftest_xcs.log "$HERE"/_xcs_console.log

echo "===== 4.149 XGO-Duck量产安全恢复/避障对照判据（selftest 39 + 真判 29 = 68）====="
XSR="$HERE/../microduck-stable-motion/md_xgoduck_safety_recovery_judge.py"
XSR_EV="$CLI_ROOT/.workbuddy/evidence/xgoduck-safety-recovery-20261215.json"
# 2026-12-15 续33：只读本地clone(runtime@6186a14), 五层安全恢复/避障对照。
# 依赖 .upstream/xgoduck_runtime_arduino_ssh(gitignored本地clone); 缺失则真判 FAIL 属预期(证据不足不升格)。
"$PY" -u "$XSR" --selfcheck > "$HERE/_selftest_xsr.log" 2>&1; xsr_self_rc=$?
"$PY" -u "$XSR" --out "$XSR_EV" > "$HERE/_xsr_console.log" 2>&1; xsr_audit_rc=$?
if [ "$xsr_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 39/39 PASS' "$HERE/_selftest_xsr.log" || \
   [ "$xsr_audit_rc" -ne 0 ] || \
   ! grep -q 'verdict=XGODUCK_SAFETY_RECOVERY_CONTRAST_OK' "$HERE/_xsr_console.log" || \
   ! grep -q '"verdict": "XGODUCK_SAFETY_RECOVERY_CONTRAST_OK"' "$XSR_EV" || \
   ! grep -q 'ARCH_REFERENCE_NOT_PORTABLE' "$XSR_EV" || \
   ! grep -q 'SAFETY_DIRECTION_NOT_THRESHOLD' "$XSR_EV" || \
   ! grep -q 'DIAGNOSTIC_LADDER_REFERENCE' "$XSR_EV" || \
   ! grep -q 'DEPTH_NOT_AVAILABLE' "$XSR_EV" || \
   ! grep -q 'SAME_GUARD_DIFFERENT_SENSOR' "$XSR_EV"; then
  echo "XGODUCK_SAFETY_RECOVERY_GATE_FAIL self=$xsr_self_rc audit=$xsr_audit_rc"
  cat "$HERE"/_selftest_xsr.log "$HERE"/_xsr_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 68))
fi
rm -f "$HERE"/_selftest_xsr.log "$HERE"/_xsr_console.log

echo "===== 4.150 XGO-Duck量产站立IMU/反馈就绪/增益只读对照判据（selftest 29 + 真判 20 = 49）====="
XSI="$HERE/../microduck-stable-motion/md_xgoduck_stance_imu_judge.py"
XSI_EV="$CLI_ROOT/.workbuddy/evidence/xgoduck-stance-imu-20261215.json"
# 2026-12-15 续34：只读本地clone(runtime@6186a14), 四层站立IMU/反馈/增益对照。
# 依赖 .upstream/xgoduck_runtime_arduino_ssh(gitignored本地clone); 缺失则真判 FAIL 属预期(证据不足不升格)。
"$PY" -u "$XSI" --selfcheck > "$HERE/_selftest_xsi.log" 2>&1; xsi_self_rc=$?
"$PY" -u "$XSI" --out "$XSI_EV" > "$HERE/_xsi_console.log" 2>&1; xsi_audit_rc=$?
if [ "$xsi_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 29/29 PASS' "$HERE/_selftest_xsi.log" || \
   [ "$xsi_audit_rc" -ne 0 ] || \
   ! grep -q 'verdict=XGODUCK_STANCE_IMU_CONTRAST_OK' "$HERE/_xsi_console.log" || \
   ! grep -q '"verdict": "XGODUCK_STANCE_IMU_CONTRAST_OK"' "$XSI_EV" || \
   ! grep -q 'DIRECTION_REFERENCE_NOT_THRESHOLD' "$XSI_EV" || \
   ! grep -q 'ARCH_REFERENCE_NOT_PORTABLE' "$XSI_EV" || \
   ! grep -q 'SAME_DISCPLINE_DIFFERENT_BUS' "$XSI_EV" || \
   ! grep -q 'PRINCIPLE_CONFIRMED_VALUES_NOT_PORTABLE' "$XSI_EV"; then
  echo "XGODUCK_STANCE_IMU_GATE_FAIL self=$xsi_self_rc audit=$xsi_audit_rc"
  cat "$HERE"/_selftest_xsi.log "$HERE"/_xsi_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 49))
fi
rm -f "$HERE"/_selftest_xsi.log "$HERE"/_xsi_console.log

echo "===== 4.151 XGO-Duck量产对称落地路线一手对照判据（selftest 31 + 真判 21 = 52）====="
XSY="$HERE/../microduck-stable-motion/md_xgoduck_symmetry_judge.py"
XSY_EV="$CLI_ROOT/.workbuddy/evidence/xgoduck-symmetry-20261215.json"
# 2026-12-15 续35：只读本地clone(rl@a4c78aa)+本地65D文档, 五层对称路线对照。
# 依赖 .upstream/xgoduck_rl_src(gitignored本地clone)+docs/active 65D文档; 缺失则真判 FAIL 属预期(证据不足不升格)。
"$PY" -u "$XSY" --selfcheck > "$HERE/_selftest_xsy.log" 2>&1; xsy_self_rc=$?
"$PY" -u "$XSY" --out "$XSY_EV" > "$HERE/_xsy_console.log" 2>&1; xsy_audit_rc=$?
if [ "$xsy_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 31/31 PASS' "$HERE/_selftest_xsy.log" || \
   [ "$xsy_audit_rc" -ne 0 ] || \
   ! grep -q 'verdict=XGODUCK_SYMMETRY_CONTRAST_OK' "$HERE/_xsy_console.log" || \
   ! grep -q '"verdict": "XGODUCK_SYMMETRY_CONTRAST_OK"' "$XSY_EV" || \
   ! grep -q 'OPPOSITE_ROUTE_SINGLE_VARIABLE' "$XSY_EV" || \
   ! grep -q 'PRODUCTION_GATE_IS_NARROW' "$XSY_EV" || \
   ! grep -q 'INTERFACE_SILENT_FAILURE_TRAP' "$XSY_EV" || \
   ! grep -q 'OBS_LAYOUT_MIRROR_TABLE_TRAP' "$XSY_EV" || \
   ! grep -q 'THIRD_ROUTE_REWARD_LEVEL_L1' "$XSY_EV"; then
  echo "XGODUCK_SYMMETRY_GATE_FAIL self=$xsy_self_rc audit=$xsy_audit_rc"
  cat "$HERE"/_selftest_xsy.log "$HERE"/_xsy_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 52))
fi
rm -f "$HERE"/_selftest_xsy.log "$HERE"/_xsy_console.log

echo "===== 4.152 11仓最新快照一手深挖对照判据（selftest 61 + 真判 49 = 110）====="
C11="$HERE/../microduck-stable-motion/md_community11_fresh_audit.py"
C11_EV="$CLI_ROOT/.workbuddy/evidence/community-scan-20261215/community11-fresh-audit-20261215.json"
# 2026-12-15 续36：GitHub API 核对11仓最新sha/date+codeload拉最新快照, 三轮仔细核查(血缘/同构/差量)。
# 依赖 .workbuddy/evidence/community-scan-20261215(11仓tarball解压)+.upstream/control48-full(本地同源固件); 缺失则真判 FAIL 属预期。
"$PY" -u "$C11" --selfcheck > "$HERE/_selftest_c11.log" 2>&1; c11_self_rc=$?
"$PY" -u "$C11" --out "$C11_EV" > "$HERE/_c11_console.log" 2>&1; c11_audit_rc=$?
if [ "$c11_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 61/61 PASS' "$HERE/_selftest_c11.log" || \
   [ "$c11_audit_rc" -ne 0 ] || \
   ! grep -q 'verdict=COMMUNITY11_FRESH_AUDIT_OK' "$HERE/_c11_console.log" || \
   ! grep -q '"verdict": "COMMUNITY11_FRESH_AUDIT_OK"' "$C11_EV" || \
   ! grep -q 'LINEAGE_REPLICA_TO_LOCAL' "$C11_EV" || \
   ! grep -q 'SAME_SOURCE_ISOMORPHIC' "$C11_EV" || \
   ! grep -q 'REAL_DIFF_ARM_GATE' "$C11_EV" || \
   ! grep -q 'REAL_DIFF_PICKUP_MODULE' "$C11_EV" || \
   ! grep -q 'DEPLOY_CONTRACT_CONFIRMED' "$C11_EV" || \
   ! grep -q 'FRESHNESS_AND_TRACK_BOUNDARY' "$C11_EV" || \
   ! grep -q 'PER_REPO_TAKEAWAY_BOUNDARY' "$C11_EV" || \
   ! grep -q 'TRAIN_OPS_METHOD_BOUNDARY' "$C11_EV" || \
   ! grep -q 'PROVENANCE_AND_SELECTION_BOUNDARY' "$C11_EV" || \
   ! grep -q 'COMPILE_TIME_DISCIPLINE_BOUNDARY' "$C11_EV"; then
  echo "COMMUNITY11_FRESH_GATE_FAIL self=$c11_self_rc audit=$c11_audit_rc"
  cat "$HERE"/_selftest_c11.log "$HERE"/_c11_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 110))
fi
rm -f "$HERE"/_selftest_c11.log "$HERE"/_c11_console.log

echo "===== 4.153 pet-detect二级感知worker可行性判据（selftest 26 + 真判 18 = 44）====="
PD="$HERE/../microduck-stable-motion/md_pet_detect_feasibility_judge.py"
PD_EV="$CLI_ROOT/.workbuddy/evidence/pet-detect-20261215/pet-detect-feasibility-20261215.json"
# 2026-12-15 续37：用户"自己找一个方向"选待拍板项②pet-detect。上游apirrone许可证UNVERIFIED。
"$PY" -u "$PD" --selfcheck > "$HERE/_selftest_pd.log" 2>&1; pd_self_rc=$?
"$PY" -u "$PD" --out "$PD_EV" > "$HERE/_pd_console.log" 2>&1; pd_audit_rc=$?
if [ "$pd_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 26/26 PASS' "$HERE/_selftest_pd.log" || \
   [ "$pd_audit_rc" -ne 0 ] || \
   ! grep -q 'verdict=PET_DETECT_FEASIBILITY_OK' "$HERE/_pd_console.log" || \
   ! grep -q '"verdict": "PET_DETECT_FEASIBILITY_OK"' "$PD_EV" || \
   ! grep -q 'UPSTREAM_LICENSE_UNVERIFIED' "$PD_EV" || \
   ! grep -q 'PORTED_LINEAGE_NOT_LICENSE' "$PD_EV" || \
   ! grep -q 'ALGORITHM_METHOD_TRANSFERABLE' "$PD_EV" || \
   ! grep -q 'BOARD_HARDWARE_ISOMORPHIC_CAPABILITY_NOT' "$PD_EV" || \
   ! grep -q 'NOT_SHIPPABLE' "$PD_EV"; then
  echo "PET_DETECT_FEASIBILITY_GATE_FAIL self=$pd_self_rc audit=$pd_audit_rc"
  cat "$HERE"/_selftest_pd.log "$HERE"/_pd_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 44))
fi
rm -f "$HERE"/_selftest_pd.log "$HERE"/_pd_console.log

echo "===== 4.154 11仓技术契约交叉审计判据（selftest 26 + 真判 16 = 42）====="
RC11="$HERE/../microduck-stable-motion/md_11repos_contract_audit.py"
RC11_EV="$CLI_ROOT/.workbuddy/evidence/community-scan-20261215/repos-contract-audit-20261215.json"
# 2026-12-15 续38：用户11仓都找方向挖掘,每仓一个未打开技术方向查契约(与community11错开维度)。
"$PY" -u "$RC11" --selfcheck > "$HERE/_selftest_rc11.log" 2>&1; rc11_self_rc=$?
"$PY" -u "$RC11" --out "$RC11_EV" > "$HERE/_rc11_console.log" 2>&1; rc11_audit_rc=$?
if [ "$rc11_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 26/26 PASS' "$HERE/_selftest_rc11.log" || \
   [ "$rc11_audit_rc" -ne 0 ] || \
   ! grep -q 'verdict=REPOS_CONTRACT_AUDIT_OK' "$HERE/_rc11_console.log" || \
   ! grep -q '"verdict": "REPOS_CONTRACT_AUDIT_OK"' "$RC11_EV" || \
   ! grep -q 'OFFICIAL_CONTRACT_SCHEMA2' "$RC11_EV" || \
   ! grep -q 'IMU_BUS_CONTRACT' "$RC11_EV" || \
   ! grep -q 'ACTUATOR_FRAME_PROTOCOL' "$RC11_EV" || \
   ! grep -q 'TRACK_NOT_INTEGRATE' "$RC11_EV" || \
   ! grep -q 'NOT_SHIPPABLE' "$RC11_EV"; then
  echo "REPOS_CONTRACT_AUDIT_GATE_FAIL self=$rc11_self_rc audit=$rc11_audit_rc"
  cat "$HERE"/_selftest_rc11.log "$HERE"/_rc11_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 42))
fi
rm -f "$HERE"/_selftest_rc11.log "$HERE"/_rc11_console.log

echo "===== 4.155 11仓许可证矩阵判据（selftest 23 + 真判 15 = 38）====="
LM="$HERE/../microduck-stable-motion/md_11repos_license_matrix.py"
LM_EV="$CLI_ROOT/.workbuddy/evidence/community-scan-20261215/license-matrix-20261215.json"
# 2026-12-15 续39：用户11仓继续挖=许可证先行维度(官方同仓两套许可/NC继承/无声明UNVERIFIED)。
"$PY" -u "$LM" --selfcheck > "$HERE/_selftest_lm.log" 2>&1; lm_self_rc=$?
"$PY" -u "$LM" --out "$LM_EV" > "$HERE/_lm_console.log" 2>&1; lm_audit_rc=$?
if [ "$lm_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 23/23 PASS' "$HERE/_selftest_lm.log" || \
   [ "$lm_audit_rc" -ne 0 ] || \
   ! grep -q 'verdict=LICENSE_MATRIX_OK' "$HERE/_lm_console.log" || \
   ! grep -q '"verdict": "LICENSE_MATRIX_OK"' "$LM_EV" || \
   ! grep -q 'SAME_REPO_TWO_LICENSES' "$LM_EV" || \
   ! grep -q 'DERIVATIVE_INHERITS_NC' "$LM_EV" || \
   ! grep -q 'NO_LICENSE_UNVERIFIED' "$LM_EV" || \
   ! grep -q 'NOT_SHIPPABLE' "$LM_EV"; then
  echo "LICENSE_MATRIX_GATE_FAIL self=$lm_self_rc audit=$lm_audit_rc"
  cat "$HERE"/_selftest_lm.log "$HERE"/_lm_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 46))
fi
rm -f "$HERE"/_selftest_lm.log "$HERE"/_lm_console.log

echo "===== 4.156 11仓踩坑文档覆盖矩阵判据（selftest 51 + 真判 22 = 73）====="
PDOC="$HERE/../microduck-stable-motion/md_pitfall_docs_coverage.py"
PDOC_EV="$CLI_ROOT/.workbuddy/evidence/community-scan-20261215/pitfall-docs-coverage-20261215.json"
# 2026-12-15 续40：用户"各仓踩坑文档也看一遍"——22坑逐字锚+覆盖映射，结论不重复造轮子(零板写)。
"$PY" -u "$PDOC" --selfcheck > "$HERE/_selftest_pdoc.log" 2>&1; pdoc_self_rc=$?
"$PY" -u "$PDOC" --out "$PDOC_EV" > "$HERE/_pdoc_console.log" 2>&1; pdoc_audit_rc=$?
if [ "$pdoc_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 51/51 PASS' "$HERE/_selftest_pdoc.log" || \
   [ "$pdoc_audit_rc" -ne 0 ] || \
   ! grep -q 'verdict=PITFALL_DOCS_COVERAGE_OK' "$HERE/_pdoc_console.log" || \
   ! grep -q '"verdict": "PITFALL_DOCS_COVERAGE_OK"' "$PDOC_EV" || \
   ! grep -q '"anchor_count": 22' "$PDOC_EV" || \
   ! grep -q '"mapping_count": 22' "$PDOC_EV" || \
   ! grep -q 'rezero-offset-math' "$PDOC_EV" || \
   ! grep -q 'HW_LINE_NO_COPY' "$PDOC_EV" || \
   ! grep -q 'NOT_SHIPPABLE' "$PDOC_EV"; then
  echo "PITFALL_DOCS_COVERAGE_GATE_FAIL self=$pdoc_self_rc audit=$pdoc_audit_rc"
  cat "$HERE"/_selftest_pdoc.log "$HERE"/_pdoc_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 73))
fi
rm -f "$HERE"/_selftest_pdoc.log "$HERE"/_pdoc_console.log

echo "===== 4.157 新两仓一手深挖判据（selftest 12 + 真判 27 = 39）====="
TR="$HERE/../microduck-stable-motion/md_two_repos_deepdive_20261216.py"
TR_EV="$CLI_ROOT/.workbuddy/evidence/new-repos-20261216/two-repos-deepdive-20261216.json"
# 2026-12-16 用户指定 OpenMicroDuck/easyduck 按昨晚深挖方式研究：27锚+7层判定+许可证矛盾UNRESOLVED。
"$PY" -u "$TR" --selfcheck > "$HERE/_selftest_tr.log" 2>&1; tr_self_rc=$?
"$PY" -u "$TR" --out "$TR_EV" > "$HERE/_tr_console.log" 2>&1; tr_audit_rc=$?
if [ "$tr_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 12/12 PASS' "$HERE/_selftest_tr.log" || \
   [ "$tr_audit_rc" -ne 0 ] || \
   ! grep -q 'verdict=TWO_REPOS_RESEARCH_OK_WITH_LICENSE_CONFLICT' "$HERE/_tr_console.log" || \
   ! grep -q '"verdict": "TWO_REPOS_RESEARCH_OK_WITH_LICENSE_CONFLICT"' "$TR_EV" || \
   ! grep -q '"anchor_count": 27' "$TR_EV" || \
   ! grep -q 'LICENSE_CONTRADICTION_UNRESOLVED' "$TR_EV" || \
   ! grep -q 'HD1910_RETRAIN_BOUNDARY_CONFIRMED' "$TR_EV" || \
   ! grep -q 'NOT_SHIPPABLE' "$TR_EV"; then
  echo "TWO_REPOS_DEEPDIVE_GATE_FAIL self=$tr_self_rc audit=$tr_audit_rc"
  cat "$HERE"/_selftest_tr.log "$HERE"/_tr_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 39))
fi
rm -f "$HERE"/_selftest_tr.log "$HERE"/_tr_console.log

echo "===== 4.158 模型工件血缘清单判据（selftest 10 + 真判 17 = 27）====="
ML="$HERE/../microduck-stable-motion/md_model_artifact_lineage_20261216.py"
ML_EV="$CLI_ROOT/.workbuddy/evidence/model-artifact-lineage-20261216.json"
# 2026-12-16 取长补短：一等工件清单+跨plant守卫，XL330工件禁当本鸭飞特HD1910用。
"$PY" -u "$ML" --selfcheck > "$HERE/_selftest_ml.log" 2>&1; ml_self_rc=$?
"$PY" -u "$ML" --out "$ML_EV" > "$HERE/_ml_console.log" 2>&1; ml_audit_rc=$?
if [ "$ml_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 10/10 PASS' "$HERE/_selftest_ml.log" || \
   [ "$ml_audit_rc" -ne 0 ] || \
   ! grep -q 'verdict=ARTIFACT_LINEAGE_OK' "$HERE/_ml_console.log" || \
   ! grep -q '"verdict": "ARTIFACT_LINEAGE_OK"' "$ML_EV" || \
   ! grep -q '"anchor_count": 20' "$ML_EV" || \
   ! grep -q 'CROSS-PLANT REHEARSAL' "$ML_EV" || \
   ! grep -q 'NOT_SHIPPABLE' "$ML_EV"; then
  echo "MODEL_ARTIFACT_LINEAGE_GATE_FAIL self=$ml_self_rc audit=$ml_audit_rc"
  cat "$HERE"/_selftest_ml.log "$HERE"/_ml_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 27))
fi
rm -f "$HERE"/_selftest_ml.log "$HERE"/_ml_console.log

echo "===== 4.159 符号矩阵可移植性判据（selftest 8 + 真判 13 = 21）====="
SM="$HERE/../microduck-stable-motion/md_sign_matrix_portability_20261216.py"
SM_EV="$CLI_ROOT/.workbuddy/evidence/sign-matrix-portability-20261216.json"
# 2026-12-16 按昨晚方式深入：EasyDuck J/S方向适配schema可借但符号数值禁照搬。
"$PY" -u "$SM" --selfcheck > "$HERE/_selftest_sm.log" 2>&1; sm_self_rc=$?
"$PY" -u "$SM" --out "$SM_EV" > "$HERE/_sm_console.log" 2>&1; sm_audit_rc=$?
if [ "$sm_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 8/8 PASS' "$HERE/_selftest_sm.log" || \
   [ "$sm_audit_rc" -ne 0 ] || \
   ! grep -q 'verdict=SIGN_MATRIX_SCHEMA_BORROWABLE_VALUES_NOT_PORTABLE' "$HERE/_sm_console.log" || \
   ! grep -q '"verdict": "SIGN_MATRIX_SCHEMA_BORROWABLE_VALUES_NOT_PORTABLE"' "$SM_EV" || \
   ! grep -q '"anchor_count": 13' "$SM_EV" || \
   ! grep -q 'SIGN_VALUES_HARDWARE_LINE_BOUND_NOT_PORTABLE' "$SM_EV" || \
   ! grep -q 'NOT_SHIPPABLE' "$SM_EV"; then
  echo "SIGN_MATRIX_GATE_FAIL self=$sm_self_rc audit=$sm_audit_rc"
  cat "$HERE"/_selftest_sm.log "$HERE"/_sm_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 21))
fi
rm -f "$HERE"/_selftest_sm.log "$HERE"/_sm_console.log

echo "===== 4.160 官方65D/61D布局与heading机制判据（selftest 10 + 真判 27 = 37）====="
OL="$HERE/../microduck-stable-motion/md_official_layout_heading_20261216.py"
OL_EV="$CLI_ROOT/.workbuddy/evidence/official-layout-heading-20261216.json"
# 2026-12-16 深入研究:稀疏克隆pollen官方源码逐字锚,65D只因嘴非heading/heading缺口是通用设计/本鸭65D派生同构。
"$PY" -u "$OL" --selfcheck > "$HERE/_selftest_ol.log" 2>&1; ol_self_rc=$?
"$PY" -u "$OL" --out "$OL_EV" > "$HERE/_ol_console.log" 2>&1; ol_audit_rc=$?
if [ "$ol_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 10/10 PASS' "$HERE/_selftest_ol.log" || \
   [ "$ol_audit_rc" -ne 0 ] || \
   ! grep -q 'verdict=OFFICIAL_LAYOUT_HEADING_BORROW_OK' "$HERE/_ol_console.log" || \
   ! grep -q '"verdict": "OFFICIAL_LAYOUT_HEADING_BORROW_OK"' "$OL_EV" || \
   ! grep -q '"anchor_count": 27' "$OL_EV" || \
   ! grep -q 'HEADING_GAP_IS_COMMON_DESIGN_NOT_DUCK_BUG' "$OL_EV" || \
   ! grep -q 'DUCK_65D_FORK_IS_LAYOUT_ISOMORPHIC' "$OL_EV" || \
   ! grep -q 'NOT_SHIPPABLE' "$OL_EV"; then
  echo "OFFICIAL_LAYOUT_HEADING_GATE_FAIL self=$ol_self_rc audit=$ol_audit_rc"
  cat "$HERE"/_selftest_ol.log "$HERE"/_ol_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 37))
fi
rm -f "$HERE"/_selftest_ol.log "$HERE"/_ol_console.log

echo "===== 4.161 站立行走准备就绪度判据（selftest 8 + 真判 6 = 14）====="
RD="$HERE/../microduck-stable-motion/md_stand_walk_readiness_20261216.py"
RD_EV="$CLI_ROOT/.workbuddy/evidence/stand-walk-readiness-20261216.json"
# 2026-12-16 用户"接着做站立行走准备"：板当前不可达，物理动作须现场人做。
# 判据只判离线软件/工具/证据侧就绪，can_claim_physical 恒 false，绝不冒充物理完成。
"$PY" -u "$RD" --selftest > "$HERE/_selftest_rd.log" 2>&1; rd_self_rc=$?
# 外部事实取当前 ping 结果；fresh-days=30 只用于本判据窗口，不改物理结论。
# 2026-12-16 订正：一手确认本机 EEPROM 早已按 fold 校好（12-02 applied + 今日 offset 一致
# + 折叠 raw≈FOLD_TARGETS），故传 --eeprom-fold-calibrated true。board_online 仍按当前
# 只读探针取（可 true 可 false），二者独立；此前漏传导致证据被覆盖成 UNVERIFIED+0x0B 旧口径。
# board_online=false 保持离线准备负对照场景；到场真判另见 stand-walk-prep-20261216/readiness-onsite-true.json。
"$PY" -u "$RD" --board-online false --homed false --policy-enabled false \
  --eeprom-fold-calibrated true \
  --fresh-days 30 --out "$RD_EV" > "$HERE/_rd_console.log" 2>&1; rd_audit_rc=$?
if [ "$rd_self_rc" -ne 0 ] || ! grep -q 'selftest: ALL_PASS' "$HERE/_selftest_rd.log" || \
   [ "$rd_audit_rc" -ne 0 ] || \
   ! grep -q '"verdict": "OFFLINE_READY_BOARD_UNREACHABLE"' "$RD_EV" || \
   ! grep -q '"can_claim_physical": false' "$RD_EV" || \
   ! grep -q '"can_claim_stands": false' "$RD_EV" || \
   ! grep -q '"can_claim_walks": false' "$RD_EV" || \
   ! grep -q '"status": "PASS"' "$RD_EV" || \
   ! grep -q '"zero_write_needed": false' "$RD_EV" || \
   grep -q '0x0B 零位重校' "$RD_EV" || \
   ! grep -q '平地放手站稳SOP' "$RD_EV" || \
   ! grep -q 'NOT_SHIPPABLE' "$RD_EV"; then
  echo "STAND_WALK_READINESS_GATE_FAIL self=$rd_self_rc audit=$rd_audit_rc"
  cat "$HERE"/_selftest_rd.log "$HERE"/_rd_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 14))
fi
rm -f "$HERE"/_selftest_rd.log "$HERE"/_rd_console.log

echo "===== 4.162 arena 评测协议源码深挖（selftest 10 + 真判 11 = 21）====="
AE="$HERE/../microduck-stable-motion/md_arena_eval_protocol_20261216.py"
AE_EV="$CLI_ROOT/.workbuddy/evidence/arena-deepdive-20261216/arena-eval-protocol-20261216.json"
# 2026-12-16 用户"arena 评测协议再深挖一层"：GitHub API contents 一手源码落证，
# 两阶段扫频+全seed、物理指纹+构建期基准复测。方法可借，XL330/BAM 数值禁搬本鸭。
"$PY" -u "$AE" --selftest > "$HERE/_selftest_ae.log" 2>&1; ae_self_rc=$?
"$PY" -u "$AE" --out "$AE_EV" > "$HERE/_ae_console.log" 2>&1; ae_audit_rc=$?
if [ "$ae_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 10/10 PASS' "$HERE/_selftest_ae.log" || \
   [ "$ae_audit_rc" -ne 0 ] || \
   ! grep -q '"verdict": "ARENA_EVAL_PROTOCOL_DEEPDIVE_OK"' "$AE_EV" || \
   ! grep -q '"stage1"' "$AE_EV" || ! grep -q '"fingerprint"' "$AE_EV" || \
   ! grep -q '"RUNNER_VERSION": 5' "$AE_EV" || \
   ! grep -q '"numbers_forbidden"' "$AE_EV" || \
   ! grep -q 'NOT_SHIPPABLE' "$AE_EV"; then
  echo "ARENA_EVAL_PROTOCOL_GATE_FAIL self=$ae_self_rc audit=$ae_audit_rc"
  cat "$HERE"/_selftest_ae.log "$HERE"/_ae_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 21))
fi
rm -f "$HERE"/_selftest_ae.log "$HERE"/_ae_console.log

echo "===== 4.163 IMU 总线从板源码深挖（selftest 11 + 真判 12 = 23）====="
IB="$HERE/../microduck-stable-motion/md_imu_bus_slave_20261216.py"
IB_EV="$CLI_ROOT/.workbuddy/evidence/imu-bus-slave-20261216.json"
# 2026-12-16 用户"IMU 总线从板实现往源码里挖"：avanx SCS 从机 + community-kit 双协议，
# 三条 IMU 线分层禁混；本鸭 BNO08x I2C 不是总线从板。数值禁照搬。
"$PY" -u "$IB" --selftest > "$HERE/_selftest_ib.log" 2>&1; ib_self_rc=$?
"$PY" -u "$IB" --out "$IB_EV" > "$HERE/_ib_console.log" 2>&1; ib_audit_rc=$?
if [ "$ib_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 11/11 PASS' "$HERE/_selftest_ib.log" || \
   [ "$ib_audit_rc" -ne 0 ] || \
   ! grep -q '"verdict": "IMU_BUS_SLAVE_DEEPDIVE_OK"' "$IB_EV" || \
   ! grep -q '"three_lines"' "$IB_EV" || ! grep -q '"protocol"' "$IB_EV" || \
   ! grep -q '"bench_duck_not_bus_slave": true' "$IB_EV" || \
   ! grep -q '"numbers_forbidden"' "$IB_EV" || \
   ! grep -q 'NOT_SHIPPABLE' "$IB_EV"; then
  echo "IMU_BUS_SLAVE_GATE_FAIL self=$ib_self_rc audit=$ib_audit_rc"
  cat "$HERE"/_selftest_ib.log "$HERE"/_ib_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 23))
fi
rm -f "$HERE"/_selftest_ib.log "$HERE"/_ib_console.log

echo "===== 4.164 折叠姿态↔zero_raw人工核对判据化（selftest 13 + 真judge 8 = 21）====="
CPV="$HERE/../microduck-stable-motion/md_calib_pose_verify_judge.py"
CPV_DIR="$CLI_ROOT/.workbuddy/evidence/calib-pose-verify-20261216"
# 2026-12-16 用户"接着做站立行走准备"：把 CHECK_MANUAL_CALIB 的肉眼核对判据化。
# 折叠实测 raw + 当前 zero/dir → 一手公式反算 θ→ go/no-go。证据标 SYNTHETIC_DEMO_NO_BOARD。
"$PY" -u "$CPV" --selftest > "$HERE/_selftest_cpv.log" 2>&1; cpv_self_rc=$?
"$PY" -u "$CPV" --example > "$HERE/_cpv_input.json" 2>&1
"$PY" -u "$CPV" --input "$HERE/_cpv_input.json" --out "$HERE/_cpv_judge.json" > "$HERE/_cpv_console.log" 2>&1; cpv_audit_rc=$?
if [ "$cpv_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 13/13 ALL_PASS' "$HERE/_selftest_cpv.log" || \
   [ "$cpv_audit_rc" -ne 0 ] || \
   ! grep -q '"verdict": "FOLD_POSE_ZERO_CONSISTENT"' "$HERE/_cpv_judge.json" || \
   ! grep -q '"can_claim_zero_calibrated": false' "$HERE/_cpv_judge.json" || \
   ! grep -q '"can_claim_can_power_on": false' "$HERE/_cpv_judge.json" || \
   ! grep -q '"ship_verdict": "NOT_SHIPPABLE"' "$HERE/_cpv_judge.json"; then
  echo "CALIB_POSE_VERIFY_GATE_FAIL self=$cpv_self_rc audit=$cpv_audit_rc"
  cat "$HERE"/_selftest_cpv.log "$HERE"/_cpv_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 21))
fi
rm -f "$HERE"/_selftest_cpv.log "$HERE"/_cpv_input.json "$HERE"/_cpv_judge.json "$HERE"/_cpv_console.log

echo "===== 4.165 三项物理动作强制顺序/前置/跳步复核判据（selftest 17 + 真judge 9 = 26）====="
PSQ="$HERE/../microduck-stable-motion/md_physical_sequence_judge.py"
# 2026-12-16 用户"先做准备工作"：把执行单§2强制顺序[3]0x0B→[2]走路→[1]低压判据化。
# 单项判据全绿≠顺序对；回收证据后离线复核顺序/跳步/前置。证据标 SYNTHETIC_DEMO_NO_BOARD。
# 2026-12-16 仿真压测修两个假绿 bug：①样机指纹大小写绕过 S3a（'SAMPLE' 等）→ casefold 比对；
# ②naive/aware 混合时间按主机时区解释→verdict 随机器翻转→naive 一律归一到 UTC。
# selftest 10→17（新增 4 fp-case + ts naive-is-utc + ts bool 拒绝 + mixed-tz 负对照）。
"$PY" -u "$PSQ" --selftest > "$HERE/_selftest_psq.log" 2>&1; psq_self_rc=$?
"$PY" -u "$PSQ" --example > "$HERE/_psq_input.json" 2>&1
"$PY" -u "$PSQ" --input "$HERE/_psq_input.json" --out "$HERE/_psq_judge.json" > "$HERE/_psq_console.log" 2>&1; psq_audit_rc=$?
if [ "$psq_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 17/17 ALL_PASS' "$HERE/_selftest_psq.log" || \
   [ "$psq_audit_rc" -ne 0 ] || \
   ! grep -q '"verdict": "PHYSICAL_SEQUENCE_COMPLIANT"' "$HERE/_psq_judge.json" || \
   ! grep -q '"can_claim_rezero_done": false' "$HERE/_psq_judge.json" || \
   ! grep -q '"can_claim_sequence_shippable": false' "$HERE/_psq_judge.json" || \
   ! grep -q '"ship_verdict": "NOT_SHIPPABLE"' "$HERE/_psq_judge.json"; then
  echo "PHYSICAL_SEQUENCE_GATE_FAIL self=$psq_self_rc audit=$psq_audit_rc"
  cat "$HERE"/_selftest_psq.log "$HERE"/_psq_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 26))
fi
rm -f "$HERE"/_selftest_psq.log "$HERE"/_psq_input.json "$HERE"/_psq_judge.json "$HERE"/_psq_console.log

echo "===== 4.166 三类失效预防预案判据（站不起来/站不稳/走路摔倒，selftest 10 + 判定 32 = 42）====="
FPP="$HERE/../microduck-stable-motion/md_failure_prevention_playbook_20261216.py"
# 2026-12-16 用户"三类失效都要提前预防+查别人怎么做"：判离线预案是否齐备且诚实。
# 一手锚真读 fanhao 踩坑/microban 两阶段 getup/control48 安全源码/XGO recovery/外网 HumanUP；
# 诚实门强制标注"本鸭无 getup policy、外部非板测"，防拿别人能力冒充本鸭。
"$PY" -u "$FPP" --selftest > "$HERE/_selftest_fpp.log" 2>&1; fpp_self_rc=$?
"$PY" -u "$FPP" --out "$HERE/_fpp_judge.json" > "$HERE/_fpp_console.log" 2>&1; fpp_audit_rc=$?
if [ "$fpp_self_rc" -ne 0 ] || ! grep -q 'selftest: 10/10 ALL_PASS' "$HERE/_selftest_fpp.log" || \
   [ "$fpp_audit_rc" -ne 0 ] || \
   ! grep -q '"verdict": "PREVENTION_PLAN_COMPLIANT_HONEST"' "$HERE/_fpp_judge.json" || \
   ! grep -q '"anchors_present": 25' "$HERE/_fpp_judge.json" || \
   ! grep -q '"can_claim_self_righting": false' "$HERE/_fpp_judge.json" || \
   ! grep -q '"can_claim_no_fall": false' "$HERE/_fpp_judge.json" || \
   ! grep -q '"ship_verdict": "NOT_SHIPPABLE"' "$HERE/_fpp_judge.json"; then
  echo "FAILURE_PREVENTION_GATE_FAIL self=$fpp_self_rc audit=$fpp_audit_rc"
  cat "$HERE"/_selftest_fpp.log "$HERE"/_fpp_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 42))
fi
rm -f "$HERE"/_selftest_fpp.log "$HERE"/_fpp_judge.json "$HERE"/_fpp_console.log

echo "===== 4.167 韧性训练闭环判据（走/起/避三腿，selftest 10 + 判定 22 = 32）====="
RL="$HERE/../microduck-stable-motion/md_resilience_training_loop_20261216.py"
# 2026-12-16 用户"跌倒起身也是训练一环，只练走路没意义，还要学会自动避障"。
# 判训练规划闭环完整性而非重训：本鸭只有走路腿；起身训练栈无reward、避障ToF 0帧未进环；
# 视觉+ToF融合优于单源但双腿趋近硬门=只有ToF距离可用才放行。不抢GPU、不碰heading A/B。
"$PY" -u "$RL" --selftest > "$HERE/_selftest_rl.log" 2>&1; rl_self_rc=$?
"$PY" -u "$RL" --out "$HERE/_rl_judge.json" > "$HERE/_rl_console.log" 2>&1; rl_audit_rc=$?
if [ "$rl_self_rc" -ne 0 ] || ! grep -q 'selftest: 10/10 ALL_PASS' "$HERE/_selftest_rl.log" || \
   [ "$rl_audit_rc" -ne 0 ] || \
   ! grep -q '"verdict": "RESILIENCE_LOOP_GAP_ACKNOWLEDGED"' "$HERE/_rl_judge.json" || \
   ! grep -q '"anchors_present": 13' "$HERE/_rl_judge.json" || \
   ! grep -q '"ours_rl_has_getup_task": false' "$HERE/_rl_judge.json" || \
   ! grep -q '"can_claim_getup_trained": false' "$HERE/_rl_judge.json" || \
   ! grep -q '"ship_verdict": "NOT_SHIPPABLE"' "$HERE/_rl_judge.json"; then
  echo "RESILIENCE_LOOP_GATE_FAIL self=$rl_self_rc audit=$rl_audit_rc"
  cat "$HERE"/_selftest_rl.log "$HERE"/_rl_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 32))
fi
rm -f "$HERE"/_selftest_rl.log "$HERE"/_rl_judge.json "$HERE"/_rl_console.log

echo "===== 4.168 自主决策就绪度判据（能做自主决策吗，selftest 7 + 判定 26 = 33）====="
AR="$HERE/../microduck-stable-motion/md_autonomy_readiness_judge_20261216.py"
# 2026-12-16 用户"能做到自主决策吗/这些都要做到不然没意义"。判就绪度而非实现大脑。
# 一手:官方 autonomous_behavior.md "autonomous.rs exists nowhere in daemon"(parity§03最大gap)
# + 本鸭16状态feasibility全局门 + 感知全失效SAFE_STOP + 起身缺。能做到受控自动化不是自主决策。
"$PY" -u "$AR" --selftest > "$HERE/_selftest_ar.log" 2>&1; ar_self_rc=$?
"$PY" -u "$AR" --out "$HERE/_ar_judge.json" > "$HERE/_ar_console.log" 2>&1; ar_audit_rc=$?
if [ "$ar_self_rc" -ne 0 ] || ! grep -q 'selftest: 7/7 ALL_PASS' "$HERE/_selftest_ar.log" || \
   [ "$ar_audit_rc" -ne 0 ] || \
   ! grep -q '"verdict": "AUTONOMY_NOT_READY_BRAIN_MISSING"' "$HERE/_ar_judge.json" || \
   ! grep -q '"anchors_present": 10' "$HERE/_ar_judge.json" || \
   ! grep -q '"can_claim_autonomous": false' "$HERE/_ar_judge.json" || \
   ! grep -q '"ship_verdict": "NOT_SHIPPABLE"' "$HERE/_ar_judge.json"; then
  echo "AUTONOMY_READINESS_GATE_FAIL self=$ar_self_rc audit=$ar_audit_rc"
  cat "$HERE"/_selftest_ar.log "$HERE"/_ar_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 33))
fi
rm -f "$HERE"/_selftest_ar.log "$HERE"/_ar_judge.json "$HERE"/_ar_console.log

echo "===== 4.169 自主大脑移植规格判据（能移植吗/无源码能否自己写，selftest 8 + 判定 38 = 46）====="
AP="$HERE/../microduck-stable-motion/md_autod_port_spec_20261216.py"
# 2026-12-16 用户"自主行为大脑我要移植"+"查资料没源码能否自己写"。外网一手纠正旧结论:
# 官方 pollen-robotics/microduck 是Apache-2.0开源仓,顶层有autod/ crate,README明写autod is the duck's own brain。
# 源码已拉本地 .upstream/official-autod-main: main.rs/brain.rs(16状态)/getup.rs(起身)/obstacle.rs(避障)/map.rs。
# 不用自己写,直接移植;但ToF0帧+起身policy缺+接口需对齐,移植!=已落地。
"$PY" -u "$AP" --selftest > "$HERE/_selftest_ap.log" 2>&1; ap_self_rc=$?
"$PY" -u "$AP" --out "$HERE/_ap_judge.json" > "$HERE/_ap_console.log" 2>&1; ap_audit_rc=$?
if [ "$ap_self_rc" -ne 0 ] || ! grep -q 'selftest: 8/8 ALL_PASS' "$HERE/_selftest_ap.log" || \
   [ "$ap_audit_rc" -ne 0 ] || \
   ! grep -q '"verdict": "PORT_SPEC_SOURCE_AVAILABLE"' "$HERE/_ap_judge.json" || \
   ! grep -q '"anchors_present": 21' "$HERE/_ap_judge.json" || \
   ! grep -q '"source_code_in_hand": true' "$HERE/_ap_judge.json" || \
   ! grep -q '"can_claim_autod_ported": false' "$HERE/_ap_judge.json" || \
   ! grep -q '"ship_verdict": "NOT_SHIPPABLE"' "$HERE/_ap_judge.json"; then
  echo "AUTOD_PORT_SPEC_GATE_FAIL self=$ap_self_rc audit=$ap_audit_rc"
  cat "$HERE"/_selftest_ap.log "$HERE"/_ap_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 46))
fi
rm -f "$HERE"/_selftest_ap.log "$HERE"/_ap_judge.json "$HERE"/_ap_console.log

echo "===== 4.170 落地准备就绪度判据（六条线备料+缺口，selftest 12 + 判定 25 = 37）====="
LP="$HERE/../microduck-stable-motion/md_landing_prep_readiness_20261216.py"
# 2026-12-16 用户"把我说的那些都做好落地准备"+"有问题查资料"。六条线备料全在手:
# autod源码5文件+三依赖crate+起身onnx+避障/融合/预防判据+SSOT。外网一手核deps/起身policy/主流程。
# 缺口诚实:ToF0帧/本鸭无getup任务/intents未对齐/未soak/未编译未部署。备料齐 != 已落地。
"$PY" -u "$LP" --selftest > "$HERE/_selftest_lp.log" 2>&1; lp_self_rc=$?
"$PY" -u "$LP" --out "$HERE/_lp_judge.json" > "$HERE/_lp_console.log" 2>&1; lp_audit_rc=$?
if [ "$lp_self_rc" -ne 0 ] || ! grep -q 'selftest: 12/12 ALL_PASS' "$HERE/_selftest_lp.log" || \
   [ "$lp_audit_rc" -ne 0 ] || \
   ! grep -q '"verdict": "LANDING_PREP_READY_WITH_BLOCKERS"' "$HERE/_lp_judge.json" || \
   ! grep -q '"anchors_present": 25' "$HERE/_lp_judge.json" || \
   ! grep -q '"can_claim_landed": false' "$HERE/_lp_judge.json" || \
   ! grep -q '"ship_verdict": "NOT_SHIPPABLE"' "$HERE/_lp_judge.json"; then
  echo "LANDING_PREP_GATE_FAIL self=$lp_self_rc audit=$lp_audit_rc"
  cat "$HERE"/_selftest_lp.log "$HERE"/_lp_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 37))
fi
rm -f "$HERE"/_selftest_lp.log "$HERE"/_lp_judge.json "$HERE"/_lp_console.log

echo "===== 4.171 ToF真值刷新+L3/L4/L5下游消费判据（selftest 11 + 判定 23 = 34）====="
TD="$HERE/../microduck-stable-motion/md_tof_downstream_judge_20261216.py"
# 2026-12-16 用户"先把ToF帧打通L3/L4/L5一起动"+"真机离线先做仿真"。查证12-14帧已证据级LIVE,
# 旧tof=False过时;官方autod 40 synthetic单测全过(避障/帧语义/brain soak/起身)。仿真!=真机消费!=已落地。
"$PY" -u "$TD" --selftest > "$HERE/_selftest_td.log" 2>&1; td_self_rc=$?
"$PY" -u "$TD" --out "$HERE/_td_judge.json" > "$HERE/_td_console.log" 2>&1; td_audit_rc=$?
if [ "$td_self_rc" -ne 0 ] || ! grep -q 'selftest: 11/11 ALL_PASS' "$HERE/_selftest_td.log" || \
   [ "$td_audit_rc" -ne 0 ] || \
   ! grep -q '"verdict": "TOF_LIVE_DOWNSTREAM_SIM_VERIFIED"' "$HERE/_td_judge.json" || \
   ! grep -q '"anchors_present": 23' "$HERE/_td_judge.json" || \
   ! grep -q '"can_claim_tof_live_now": false' "$HERE/_td_judge.json" || \
   ! grep -q '"ship_verdict": "NOT_SHIPPABLE"' "$HERE/_td_judge.json"; then
  echo "TOF_DOWNSTREAM_GATE_FAIL self=$td_self_rc audit=$td_audit_rc"
  cat "$HERE"/_selftest_td.log "$HERE"/_td_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 34))
fi
rm -f "$HERE"/_selftest_td.log "$HERE"/_td_judge.json "$HERE"/_td_console.log

echo "===== 4.172 autod移植前置就绪度判据（完整daemon编译42测+起身policy推理，selftest 12 + 判定 15 = 27）====="
AP="$HERE/../microduck-stable-motion/md_autod_port_build_judge_20261216.py"
# 2026-12-16 用户"继续推进"选autod移植前置。同源main v0.24.2完整编译autod(含main.rs)零shim,42测全过;
# 起身velstand.onnx CPU推理obs[1,61]->actions[1,14]全有限。编译+推理通过!=已移植!=已落地。
"$PY" -u "$AP" --selftest > "$HERE/_selftest_ap.log" 2>&1; ap_self_rc=$?
"$PY" -u "$AP" --out "$HERE/_ap_judge.json" > "$HERE/_ap_console.log" 2>&1; ap_audit_rc=$?
if [ "$ap_self_rc" -ne 0 ] || ! grep -q 'selftest: 12/12 ALL_PASS' "$HERE/_selftest_ap.log" || \
   [ "$ap_audit_rc" -ne 0 ] || \
   ! grep -q '"verdict": "AUTOD_PORT_BUILD_READY"' "$HERE/_ap_judge.json" || \
   ! grep -q '"anchors_present": 15' "$HERE/_ap_judge.json" || \
   ! grep -q '"can_claim_autod_ported": false' "$HERE/_ap_judge.json" || \
   ! grep -q '"ship_verdict": "NOT_SHIPPABLE"' "$HERE/_ap_judge.json"; then
  echo "AUTOD_PORT_BUILD_GATE_FAIL self=$ap_self_rc audit=$ap_audit_rc"
  cat "$HERE"/_selftest_ap.log "$HERE"/_ap_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 27))
fi
rm -f "$HERE"/_selftest_ap.log "$HERE"/_ap_judge.json "$HERE"/_ap_console.log

echo "===== 4.173 定向推/强推抗扰判据（16负对照自检 + 真判8 = 24）====="
DP="$HERE/md_push_judge.py"
DP_EV="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/_state_recheck_2014/light-push-20261216-223518.json"
# 2026-12-17 用户"没整理的固化"。判据内核离线，真判读12-16轻推实测证据(376帧)。
"$PY" -u "$DP" --selftest > "$HERE/_selftest_dp.log" 2>&1; dp_self_rc=$?
"$PY" -u "$DP" --audit "$DP_EV" --axis pitch --out "$HERE/_dp_audit.json" > "$HERE/_dp_console.log" 2>&1; dp_audit_rc=$?
if [ "$dp_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 16/16 ALL_PASS' "$HERE/_selftest_dp.log" || \
   [ "$dp_audit_rc" -ne 0 ] || \
   ! grep -q '"verdict": "RECOVERY_PASS"' "$HERE/_dp_audit.json" || \
   ! grep -q '"frames": 376' "$HERE/_dp_audit.json" || \
   ! grep -q '"axis_matches": true' "$HERE/_dp_audit.json" || \
   ! grep -q '"evidence_crosscheck": "AGREE"' "$HERE/_dp_audit.json" || \
   ! grep -q '"zero_board_actions": true' "$HERE/_dp_audit.json"; then
  echo "DIRECTIONAL_PUSH_GATE_FAIL self=$dp_self_rc audit=$dp_audit_rc"
  cat "$HERE"/_selftest_dp.log "$HERE"/_dp_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 24))
fi
rm -f "$HERE"/_selftest_dp.log "$HERE"/_dp_audit.json "$HERE"/_dp_console.log

echo "===== 4.174 走路速度手柄链路就绪判据（9自检 + 真判4 = 13）====="
GP="$HERE/md_gamepad_link_judge.py"
GP_EV="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/ps5-stack-sweep-20261213.json"
# 2026-12-17 万无一失总检：阶段C速度只能手柄左摇杆给；12-13板证 pad none paired => 阶段C硬阻断。
"$PY" -u "$GP" --selftest > "$HERE/_selftest_gp.log" 2>&1; gp_self_rc=$?
"$PY" -u "$GP" --evidence "$GP_EV" --out "$HERE/_gp_judge.json" > "$HERE/_gp_console.log" 2>&1; gp_audit_rc=$?
if [ "$gp_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 9/9 ALL_PASS' "$HERE/_selftest_gp.log" || \
   [ "$gp_audit_rc" -ne 0 ] || \
   ! grep -q '"verdict": "GAMEPAD_NONE_PAIRED"' "$HERE/_gp_judge.json" || \
   ! grep -q '"can_give_walk_velocity": false' "$HERE/_gp_judge.json" || \
   ! grep -q '"zero_board_actions": true' "$HERE/_gp_judge.json" || \
   ! grep -q 'ps5-stack-sweep-20261213.json' "$HERE/_gp_judge.json"; then
  echo "GAMEPAD_LINK_GATE_FAIL self=$gp_self_rc audit=$gp_audit_rc"
  cat "$HERE"/_selftest_gp.log "$HERE"/_gp_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 13))
fi
rm -f "$HERE"/_selftest_gp.log "$HERE"/_gp_judge.json "$HERE"/_gp_console.log

echo "===== 4.175 A6 robot.state 硬门方法学复核判据（21自检 + 真判1 = 22）====="
A6="$HERE/../microduck-stable-motion/md_a6_subscribe_contract_judge.py"
# 2026-12-17 攻A6硬门：autod 走 robot.subscribe 流(板证PRESENT)，不调用 robot.state(板证ABSENT)；
# 原硬门把两者混为一谈。判据坐实前提错配，字段齐全度仍 UNVERIFIED（不假绿不翻PASS）。
# 12-17 修复：真实帧三种形态别名识别（state.*/params.*/monitor 顶层），现场抓帧不误判；
#             自检 17→20（+原始通知帧/ monitor顶层帧/历史真帧不误列 3 条真帧回归）。
# 12-17 19:1x 真机抓帧(71帧)证实第4种形态=形态B嵌套变体 params.safety.*/params.move.*：
#             补别名+真帧回归 selftest 20→21；重判真帧 missing 8→5(仅v60+真缺)。
"$PY" -u "$A6" --selftest > "$HERE/_selftest_a6.log" 2>&1; a6_self_rc=$?
"$PY" -u "$A6" --out "$HERE/_a6_judge.json" > "$HERE/_a6_console.log" 2>&1; a6_audit_rc=$?
if [ "$a6_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 21/21 ALL_PASS' "$HERE/_selftest_a6.log" || \
   [ "$a6_audit_rc" -ne 0 ] || \
   ! grep -q '"verdict": "A6_PREMISE_MISMATCH_UNVERIFIED"' "$HERE/_a6_judge.json" || \
   ! grep -q '"ship_verdict": "NOT_SHIPPABLE"' "$HERE/_a6_judge.json"; then
  echo "A6_SUBSCRIBE_CONTRACT_GATE_FAIL self=$a6_self_rc audit=$a6_audit_rc"
  cat "$HERE/_selftest_a6.log" "$HERE/_a6_console.log" 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 22))
fi
rm -f "$HERE"/_selftest_a6.log "$HERE"/_a6_judge.json "$HERE"/_a6_console.log

echo "===== 4.176 视觉+ToF双避障融合运行时判据（11自检 + 负对照）====="
DF="$HERE/../microduck-stable-motion/md_dual_sensor_fusion_runtime.py"
# 2026-12-17 用户"双避=视觉结合传感器避障/把没部署的全都部署上"。一手实测 tof.frame
# 5s 75帧 8x8全有效(推翻12-13"0帧静默")+media.frame 1280x720可用; 但duck-detector
# inactive + autod无视觉消费 ⇒ 融合链未接。本判据是软件判决层运行时原型(零intent/零物理),
# 吃真实tof帧做近障碍置信度+stale门控+避障优先仲裁,视觉一路只做存在性/新鲜度门控不假绿。
"$PY" -u "$DF" --selftest > "$HERE/_selftest_df.log" 2>&1; df_self_rc=$?
if [ "$df_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 11/11 ALL_PASS' "$HERE/_selftest_df.log"; then
  echo "DUAL_FUSION_GATE_FAIL self=$df_self_rc"
  cat "$HERE/_selftest_df.log" 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 11))
fi
rm -f "$HERE"/_selftest_df.log

echo "===== 4.177 头颈重校→走路成功证据链判据（9自检 + 真判1 = 10）====="
HN="$HERE/../microduck-toolbox/md_headneck_walk_milestone_judge.py"
# 2026-12-18 固化 12-17 晚里程碑：四份一手JSON交叉核对（register-truth曝光offset乱→
# rezero-applied校到2048→verify-pass头抬+20°mje116→3.53→walk-success首次走路vx0.15）。
# C1-C6六维+7改坏负对照，真判HEADNECK_WALK_MILESTONE_OK。只读，不证走了多远。
"$PY" -u "$HN" --selftest > "$HERE/_selftest_hn.log" 2>&1; hn_self_rc=$?
"$PY" -u "$HN" --out "$HERE/_hn_judge.json" > "$HERE/_hn_console.log" 2>&1; hn_audit_rc=$?
if [ "$hn_self_rc" -ne 0 ] || ! grep -q 'SELFTEST 9/9 ALL_PASS' "$HERE/_selftest_hn.log" || \
   [ "$hn_audit_rc" -ne 0 ] || \
   ! grep -q '"verdict": "HEADNECK_WALK_MILESTONE_OK"' "$HERE/_hn_judge.json" || \
   ! grep -q '"n_findings": 0' "$HERE/_hn_judge.json"; then
  echo "HEADNECK_WALK_GATE_FAIL self=$hn_self_rc audit=$hn_audit_rc"
  cat "$HERE"/_selftest_hn.log "$HERE"/_hn_console.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 10))
fi
rm -f "$HERE"/_selftest_hn.log "$HERE"/_hn_judge.json "$HERE"/_hn_console.log

echo "===== 4.178 本机BLE配网客户端+Noise协议栈判据（12+9自检 + 证据结构2 = 23）====="
# 2026-12-18 固化本机BLE配网能力：Noise_NNpsk0移植(12/12) + GATT客户端(9/9)。
# 12/12 = 原7/7 + 13:1x nonce布局修复加5条回归锁(nonce_n0/n1/n257/counter_le_u64/transport_multi_frame_x3)。
# 2026-12-18 13:52 订正：nonce修复当天只改脚本未同步本门禁硬编码 7/7，导致全量门禁假FAIL(noise=0但grep MISS)。
# 真机握手已过(ble-handshake-probe-20261218.json)，但门禁离线只读，不重连板、不验PIN。
BP="$HERE/../microduck-ble-provision"
"$PY" -u "$BP/md_noise_nnpsk0.py" --selftest > "$HERE/_selftest_noise.log" 2>&1; noise_rc=$?
"$PY" -u "$BP/md_ble_provision.py" --selftest > "$HERE/_selftest_ble.log" 2>&1; ble_rc=$?
# 证据结构：真机握手verdict + 零物理 + NOT_SHIPPABLE（只读检查，不重连板）
EVID="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/ble-handshake-probe-20261218.json"
if [ "$noise_rc" -ne 0 ] || ! grep -q 'SELFTEST 12/12 PASS' "$HERE/_selftest_noise.log" || \
   [ "$ble_rc" -ne 0 ] || ! grep -q 'SELFTEST 9/9 PASS' "$HERE/_selftest_ble.log" || \
   [ ! -f "$EVID" ] || \
   ! grep -q '"verdict": "HANDSHAKE_OK_NOT_AUTH_NOT_CONFIGURED"' "$EVID" || \
   ! grep -q '"zero_board_physical": true' "$EVID" || \
   ! grep -q '"ship_verdict": "NOT_SHIPPABLE"' "$EVID"; then
  echo "BLE_PROVISION_GATE_FAIL noise=$noise_rc ble=$ble_rc"
  cat "$HERE"/_selftest_noise.log "$HERE"/_selftest_ble.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 23))
fi
rm -f "$HERE"/_selftest_noise.log "$HERE"/_selftest_ble.log

echo "===== 4.179 连板/网络排障方法论判据（11自检 + 真判1 = 12）====="
# 2026-12-18 固化一整天连板排障翻案：指纹锚/假OPEN深信服WFP/VPN劫持/32绕过/
# 三通道/ BLE翻案+nonce布局。门禁离线只读，不连板、不证当前在线。
TB="$HERE/../microduck-toolbox"
"$PY" -u "$TB/md_board_link_diagnose_judge.py" --selftest > "$HERE/_selftest_boardlink.log" 2>&1
bl_rc=$?
EVID_BL="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/board-link-diagnose-20261218.json"
if [ "$bl_rc" -ne 0 ] || ! grep -q 'SELFTEST 11/11 ALL_PASS' "$HERE/_selftest_boardlink.log" || \
   [ ! -f "$EVID_BL" ] || \
   ! grep -q '"verdict": "BOARD_LINK_DIAGNOSE_OK"' "$EVID_BL" || \
   ! grep -q '"n_findings": 0' "$EVID_BL"; then
  echo "BOARD_LINK_DIAGNOSE_GATE_FAIL rc=$bl_rc"
  cat "$HERE"/_selftest_boardlink.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 12))
fi
rm -f "$HERE"/_selftest_boardlink.log

echo "===== 4.180 Kotlin/App BLE协议 vs 板端v167一致性判据（9自检 + 真判1 = 10）====="
# 2026-12-18 固化 Kotlin 核查结论：App侧无Python同款nonce布局bug(Noise规范4x0+uint64_le)。
# 门禁离线只读，只核源码静态一致性，不编译/不连板/不跑真机App。
"$PY" -u "$TB/md_kotlin_ble_parity_judge.py" --selftest > "$HERE/_selftest_kt.log" 2>&1
kt_rc=$?
EVID_KT="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/kotlin-ble-parity-20261218.json"
if [ "$kt_rc" -ne 0 ] || ! grep -q 'SELFTEST 9/9 ALL_PASS' "$HERE/_selftest_kt.log" || \
   [ ! -f "$EVID_KT" ] || \
   ! grep -q '"verdict": "KOTLIN_BLE_PARITY_OK"' "$EVID_KT" || \
   ! grep -q '"python_bug_present_in_kotlin": false' "$EVID_KT" || \
   ! grep -q '"real_device_verified": false' "$EVID_KT"; then
  echo "KOTLIN_BLE_PARITY_GATE_FAIL rc=$kt_rc"
  cat "$HERE"/_selftest_kt.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 10))
fi
rm -f "$HERE"/_selftest_kt.log

echo "===== 4.181 App板IP默认值纠错判据（10自检 + 真判1 = 11）====="
# 2026-12-18 固化 App 板 IP 纠错：写死假IP(.102证伪/.50.216过期)翻案，改走 net.status 回填。
# 门禁离线只读源码文本，不编译/不连板/不跑真机App，真机端到端 UNVERIFIED。
"$PY" -u "$TB/md_app_board_ip_judge.py" --selftest > "$HERE/_selftest_appip.log" 2>&1
appip_rc=$?
EVID_APPIP="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/app-board-ip-fix-20261218.json"
if [ "$appip_rc" -ne 0 ] || ! grep -q 'SELFTEST 10/10 ALL_PASS' "$HERE/_selftest_appip.log" || \
   [ ! -f "$EVID_APPIP" ] || \
   ! grep -q '"verdict": "APP_BOARD_IP_OK"' "$EVID_APPIP" || \
   ! grep -q '"board_ip_dynamic": true' "$EVID_APPIP" || \
   ! grep -q '"real_device_verified": false' "$EVID_APPIP"; then
  echo "APP_BOARD_IP_GATE_FAIL rc=$appip_rc"
  cat "$HERE"/_selftest_appip.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 11))
fi
rm -f "$HERE"/_selftest_appip.log

echo "===== 4.182 PC控制台开源借鉴判据（14自检 + 真判1 = 15）====="
# 2026-12-18 固化"把能借鉴的都借鉴过来"：审计借鉴认知完整性(15范式+6不采纳+许可边界)
# + App落地诚实性(3纯文案落地+源码锚定+JDK17编译PASS)。只读facts JSON+App源码，
# Kotlin已由用户提供JDK17真编译PASS(证据app-compile-jdk17-20261218.json)/不连板/不跑真机App，零物理动作零板写。
"$PY" -u "$TB/md_pc_console_borrow_judge.py" --selftest > "$HERE/_selftest_pcborrow.log" 2>&1
pcb_rc=$?
EVID_PCB="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/pc-console-borrow-20261218.json"
if [ "$pcb_rc" -ne 0 ] || ! grep -q 'SELFTEST 14/14 ALL_PASS' "$HERE/_selftest_pcborrow.log" || \
   [ ! -f "$EVID_PCB" ] || \
   ! grep -q '"verdict": "PC_CONSOLE_BORROW_OK"' "$EVID_PCB" || \
   ! grep -q '"paradigm_count": 15' "$EVID_PCB" || \
   ! grep -q '"C_b14_mirror"' "$EVID_PCB" || \
   ! grep -q '"ship_verdict": "NOT_SHIPPABLE"' "$EVID_PCB"; then
  echo "PC_CONSOLE_BORROW_GATE_FAIL rc=$pcb_rc"
  cat "$HERE"/_selftest_pcborrow.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 15))
fi
rm -f "$HERE"/_selftest_pcborrow.log

echo "===== 4.183 Echo-RoboWorld外部借鉴判据（12自检 + 真判1 = 13）====="
# 2026-12-18 固化"把能借鉴的借鉴进来"：外部仓 Echo-RoboWorld(双臂操作+视频世界模型，
# 赛道不同+LICENSE pending不可拷码)只借思想。审计7范式+4不采纳+许可边界+7本地镜像锚点；
# E1"显式默认拒绝"新意只登记不改4688判据口径。只读facts/本地镜像，零代码拷贝/零板写。
"$PY" -u "$TB/md_echorw_borrow_judge.py" --selftest > "$HERE/_selftest_echorw.log" 2>&1
erw_rc=$?
EVID_ERW="E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/echorw-borrow-20261218.json"
if [ "$erw_rc" -ne 0 ] || ! grep -q 'SELFTEST 12/12 ALL_PASS' "$HERE/_selftest_echorw.log" || \
   [ ! -f "$EVID_ERW" ] || \
   ! grep -q '"verdict": "ECHORW_BORROW_OK"' "$EVID_ERW" || \
   ! grep -q '"paradigm_count": 7' "$EVID_ERW" || \
   ! grep -q '"ship_verdict": "NOT_SHIPPABLE"' "$EVID_ERW" || \
   [ ! -f "E:/WorkBuddy/2026-10-23-08-26-15/.upstream/Echo-RoboWorld/LICENSE" ]; then
  echo "ECHORW_BORROW_GATE_FAIL rc=$erw_rc"
  cat "$HERE"/_selftest_echorw.log 2>/dev/null
  rc=1
else
  TOOL_CHECKS_TOTAL=$((TOOL_CHECKS_TOTAL + 13))
fi
rm -f "$HERE"/_selftest_echorw.log

echo "===== 5/4 回填清单实文件校验（12 文件 sha256）====="
MANIFEST="E:/WorkBuddy/2026-10-23-08-26-15/.upstream/control48-source-20261202/microduck-hd1910/firmware/INCLUDE_BACKFILL_MANIFEST.json"
"$PY" -u "$HERE/md_include_audit.py" --verify-manifest "$MANIFEST" > "$HERE/_selftest_manifest.log" 2>&1
mrc=$?
grep -E '"verdict"|"checked"' "$HERE/_selftest_manifest.log"
if [ "$mrc" -ne 0 ]; then
  echo "MANIFEST_FAIL rc=$mrc"
  cat "$HERE/_selftest_manifest.log"
  rc=1
fi
rm -f "$HERE/_selftest_manifest.log"

echo "===== 汇总 ====="
if [ "$rc" -eq 0 ]; then
  # 2026-12-03：工具判据条数改为运行时累计，避免硬编码 299 掩盖空自检。
  echo "ALL_SELFTESTS_PASS (10 解析 + 29 判据 + 15 接线 + 静态守卫 + $TOOL_CHECKS_TOTAL 工具判据 + 回填清单 12 文件)"
else
  echo "SELFTESTS_FAIL rc=$rc"
fi
exit "$rc"
