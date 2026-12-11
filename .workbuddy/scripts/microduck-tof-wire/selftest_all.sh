#!/usr/bin/env bash
# ToF 焊后验证链一键自检。不连板、不读口令。
set -o pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="${PY:-E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe}"

if [ ! -x "$PY" ]; then
  PY="$(command -v python3 || command -v python)"
fi

echo "=== 1/3 judge 判据自检（含负对照+元负对照） ==="
"$PY" "$HERE/md_tof_judge.py" selftest || exit 1

echo "=== 2/3 runner CLI 自检（真跑子进程，含缺 0x52 负对照） ==="
"$PY" "$HERE/md_tof_verify.py" selftest || exit 1

echo "=== 3/3 静态守卫（口令不落盘、ioctl 口径、无恒真兜底） ==="
FAILED=0
if grep -nE 'password[[:space:]]*=[[:space:]]*"[^" ]+' "$HERE"/*.py; then
  echo "GUARD_FAIL: 源码含硬编码口令"; FAILED=1
fi
if grep -nE 'I2C_RDWR[[:space:]]*=[[:space:]]*0x4807' "$HERE"/*.py; then
  echo "GUARD_FAIL: ioctl 用错 x86 0x4807"; FAILED=1
fi
if grep -nE 'or[[:space:]]+"[^"]+"[[:space:]]+not in' "$HERE"/*.py; then
  echo "GUARD_FAIL: 出现恒真兜底 or 'x' not in"; FAILED=1
fi
# 采集路径：板上脚本必须把 vin_volts 留 None（真实电压由万用表回填），
# runner 不得覆写 evidence 的 vin_volts。自检夹具里的 3.3 是测试数据，不算猜值。
if ! grep -nE '"vin_volts"[[:space:]]*:[[:space:]]*None' "$HERE/md_tof_verify_board.py"; then
  echo "GUARD_FAIL: 板上脚本 vin_volts 应留 None（不猜电压）"; FAILED=1
fi
if grep -nE 'evidence\[.[vV]in_volts.\][[:space:]]*=' "$HERE/md_tof_verify.py"; then
  echo "GUARD_FAIL: runner 覆写了 vin_volts（应由用户万用表回填）"; FAILED=1
fi
if [ "$FAILED" -ne 0 ]; then exit 1; fi
echo "STATIC_GUARDS ALL_PASS"
echo "ALL_SELFTESTS PASS"
