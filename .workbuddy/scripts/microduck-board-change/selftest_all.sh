#!/usr/bin/env bash
# 上板清单门禁：21 条变更项 + 8 条自检（含 6 组负对照），纯离线不连板。
set -o pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PY="E:/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe"
rc=0

"$PY" -u "$HERE/md_board_change_manifest.py" --selfcheck || rc=1
"$PY" -u "$HERE/md_board_change_manifest.py" --out "$HERE/_board_change_check.json" >/dev/null || rc=1
if ! grep -q '"verdict": "MANIFEST_OK"' "$HERE/_board_change_check.json"; then
  echo "GUARD_FAIL 真清单 verdict 不是 MANIFEST_OK"
  rc=1
fi
if [ ! -f "$HERE/board_change_manifest.json" ]; then
  echo "GUARD_FAIL 清单文件缺失"
  rc=1
elif grep -q '"status": "APPLIED"' "$HERE/board_change_manifest.json"; then
  echo "GUARD_FAIL 清单把计划写成执行记录"
  rc=1
fi
rm -f "$HERE/_board_change_check.json"

if [ "$rc" -eq 0 ]; then
  echo "ALL_BOARD_CHANGE_SELFTESTS_PASS (21 项 + 8 判据 + 真清单 MANIFEST_OK)"
else
  echo "BOARD_CHANGE_SELFTESTS_FAIL rc=$rc"
fi
exit "$rc"
