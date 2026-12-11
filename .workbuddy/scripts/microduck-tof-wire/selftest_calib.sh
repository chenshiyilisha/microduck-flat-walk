#!/usr/bin/env bash
# ToF 测距标定工具链门禁：判据 CLI 自检 + runner CLI 真跑 + 静态守卫。
set -o pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE" || exit 1
FAILED=0

echo "=== 1. 判据自检（含正负对照）==="
python md_tof_calib_judge.py selftest || FAILED=1

echo "=== 2. runner CLI 真跑自检 ==="
python md_tof_calib.py selftest || FAILED=1

echo "=== 3. 静态守卫：地址 7-bit 不得回退成 0x52 ==="
# 先剥行内注释再匹配：注释里解释了「0x52 是 8-bit」会自匹配（2026-12-03 踩坑）
if sed 's/#.*$//' md_tof_calib_board.py md_tof_calib_judge.py md_tof_calib.py \
   | grep -nE 'PROBE_ADDRS[[:space:]]*=.*0x52|TOF_ADDR[[:space:]]*=.*0x52'; then
  echo "GUARD_FAIL: 8-bit 0x52 回退（应为 7-bit 0x29）"; FAILED=1
fi

echo "=== 4. 静态守卫：精度常量必须是 8x8 15Hz 档 ==="
if grep -nE 'ACC_NEAR_ABS_MM[[:space:]]*=[[:space:]]*(17|20)' md_tof_calib_judge.py; then
  echo "GUARD_FAIL: 近档精度被改成 autonomous 的 ±17/±20mm"; FAILED=1
fi
if grep -nE '\("white", "dark"\):[[:space:]]*0\.04' md_tof_calib_judge.py; then
  echo "GUARD_FAIL: 远档被改成 4x4 30Hz 的 ±4%"; FAILED=1
fi

echo "=== 5. 静态守卫：真值必须外部注入，板上脚本不得含真值 ==="
if grep -nE 'true_mm|target|ambient' md_tof_calib_board.py | grep -vE '^\s*[0-9]+:\s*#|不知道|不猜'; then
  echo "GUARD_FAIL: 板上采集脚本出现真值字段（应与被测值分离）"; FAILED=1
fi

echo "=== 6. 静态守卫：指纹锚一致 ==="
ANCHOR='SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s'
if ! grep -qF "$ANCHOR" md_tof_calib.py; then
  echo "GUARD_FAIL: runner 指纹锚缺失/被改"; FAILED=1
fi

echo "=== 7. 静态守卫：runner 落盘字段 measured_mm 必须取判据的 measured ==="
if grep -nE 'point\["measured_mm"\][[:space:]]*=[[:space:]]*verdict\["measured_mm"\]' \
   md_tof_calib.py; then
  echo "GUARD_FAIL: 字段名回退 measured_mm，真机拟合会永远 usable=0"; FAILED=1
fi
if ! grep -q 'point\["tier"\] = verdict\["tier"\]' md_tof_calib.py; then
  echo "GUARD_FAIL: tier 未随点落盘，do_fit 会过滤掉所有点"; FAILED=1
fi

if [ "$FAILED" -ne 0 ]; then
  echo "ALL_CALIB_SELFTESTS FAIL"
  exit 1
fi
echo "ALL_CALIB_SELFTESTS PASS"
exit 0
