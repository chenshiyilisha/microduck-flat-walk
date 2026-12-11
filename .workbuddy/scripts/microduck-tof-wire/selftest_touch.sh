#!/usr/bin/env bash
# 触点测试工具自检（不连板、不读口令）。
set -o pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="${PY:-E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe}"
if [ ! -x "$PY" ]; then PY="$(command -v python3 || command -v python)"; fi

echo "=== 1/3 judge 判据自检（含负对照+元负对照） ==="
"$PY" "$HERE/md_tof_touch_judge.py" selftest || exit 1

echo "=== 2/3 runner CLI 自检（真跑子进程） ==="
"$PY" "$HERE/md_tof_touch.py" selftest || exit 1

echo "=== 3/3 静态守卫 ==="
FAILED=0
if grep -nE 'password[[:space:]]*=[[:space:]]*"[^" ]+' "$HERE/md_tof_touch"*.py; then
  echo "GUARD_FAIL: 源码含硬编码口令"; FAILED=1
fi
if grep -nE 'I2C_RDWR[[:space:]]*=[[:space:]]*0x4807' "$HERE/md_tof_touch"*.py; then
  echo "GUARD_FAIL: ioctl 用错 x86 0x4807"; FAILED=1
fi
# 7-bit vs 8-bit 地址坑（2026-12-03 实测）：i2c-dev/ioctl/i2cdetect 用 7-bit
# 0x29；数据手册 0x52 是 8-bit（含 R/W 位）。PROBE_ADDRS/TOF_ADDR 写成 0x52
# 会让芯片真在线也判 tof_absent。注意负对照 self.TOF_ADDR="0x52" 是故意的，
# 用行首赋值 + 具体常量名匹配，避开测试代码。
if grep -nE '^[[:space:]]*PROBE_ADDRS[[:space:]]*=.*0x52' "$HERE/md_tof_touch_board.py"; then
  echo "GUARD_FAIL: PROBE_ADDRS 用了 8-bit 0x52（应为 7-bit 0x29）"; FAILED=1
fi
if grep -nE '^[[:space:]]*TOF_ADDR[[:space:]]*=[[:space:]]*"0x52"' "$HERE/md_tof_touch_judge.py"; then
  echo "GUARD_FAIL: TOF_ADDR 用了 8-bit 0x52（应为 7-bit 0x29）"; FAILED=1
fi
if grep -nE '192\.168\.50\.216' "$HERE/md_tof_touch.py" | grep -v DEFAULT_HOST; then
  echo "GUARD_FAIL: runner 有非默认 IP 硬编码"; FAILED=1
fi
if [ "$FAILED" -ne 0 ]; then exit 1; fi
echo "STATIC_GUARDS ALL_PASS"
echo "ALL_TOUCH_SELFTESTS PASS"
