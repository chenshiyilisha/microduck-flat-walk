#!/usr/bin/env bash
# IMU I²C 轮询一手审计 · 离线自检（不连板、不读口令）
# 28 条判据含 8 组负对照：源码常量漂移、lock-free 槽被换成 Mutex、
# 文档头部 IMU 警告抹除、安装脚本版本 pin 漂移、默认地址误用、错误芯片地址、
# BNO/LSM 地址混用、源码缺失。
set -o pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PY="E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe"
rc=0

printf 'x\n' | "$PY" -u "$HERE/md_imu_i2c_audit.py" --selfcheck || rc=1

# 真源码必须解析成功，且当前配置判定为「I²C 源未启用」——不许把源码能力冒充板上已开启。
"$PY" -u "$HERE/md_imu_i2c_audit.py" --out "$HERE/_imu_i2c_evidence.json" || rc=1
if ! grep -q '"verdict": "NOT_ENABLED"' "$HERE/_imu_i2c_evidence.json"; then
  echo "GUARD_FAIL 真源码 verdict 不是 NOT_ENABLED（源码能力不得冒充板上启用）"
  rc=1
fi
# 0x6A 不得再被当成「可切的躯干 IMU」：上游一手把它标成 D1 头部 IMU。
"$PY" -u "$HERE/md_imu_i2c_audit.py" --source lsm6dsv16x --i2c-device /dev/i2c-3 \
  --i2c-address 0x6A --out "$HERE/_imu_i2c_6a.json" >/dev/null || rc=1
if ! grep -q '"verdict": "BLOCKED_HEAD_IMU_AMBIGUITY"' "$HERE/_imu_i2c_6a.json"; then
  echo "GUARD_FAIL 0x6A 未被拦为 D1 头部 IMU 歧义"
  rc=1
fi
rm -f "$HERE/_imu_i2c_evidence.json" "$HERE/_imu_i2c_6a.json"

if [ "$rc" -eq 0 ]; then
  echo "ALL_IMU_I2C_SELFTESTS_PASS (31 判据 + 10 负对照 + 真源码 verdict/C1-D1 判别)"
else
  echo "IMU_I2C_SELFTESTS_FAIL rc=$rc"
fi
exit "$rc"
