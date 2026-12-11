#!/usr/bin/env bash
# 扫码配网工具链统一门禁：四个模块 selftest 全绿才 rc=0。
# 用法：bash selftest_all.sh
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
PY="$ROOT/microduck-software/.venv-mjlab/Scripts/python.exe"
if [ ! -x "$PY" ]; then
  echo "MISSING_PY $PY" >&2
  exit 2
fi

rc=0
for mod in md_wifi_qr_parse md_wifi_qr_decode md_wifi_qr_ipc md_wifi_qr_state md_wifi_qr_run; do
  echo "=== $mod ==="
  ( cd "$HERE" && "$PY" -u "$mod.py" --selftest ) || rc=1
done

if [ "$rc" -eq 0 ]; then
  echo "ALL_WIFI_QR_SELFTESTS_PASS"
else
  echo "WIFI_QR_SELFTESTS_FAIL"
fi
exit "$rc"
