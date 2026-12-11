#!/usr/bin/env bash
# WebRTC 真机探测工具门禁：握手探针自检（7 判据含负对照）+ 对拍脚本语法。
# 真机对拍结果单独落 evidence/webrtc-live-20261204/，不进本门禁（板子可能离线）。
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
PY="$ROOT/microduck-software/.venv-mjlab/Scripts/python.exe"
UVPY="C:/Users/hejih/AppData/Roaming/uv/python/cpython-3.12-windows-x86_64-none/python.exe"
rc=0

echo "===== WebRTC 真机信令握手探针自检（7 判据 + 负对照）====="
"$PY" -u "$HERE/md_webrtc_live_hello.py" --selftest || rc=1

echo "===== 对拍脚本语法校验 ====="
if [ -x "$UVPY" ]; then
  MD_CONSUMER_SCRIPT="$HERE/md_webrtc_live_consumer.py" PYTHONPATH="/tmp/md-webrtc-live" "$UVPY" -c "import ast,os;ast.parse(open(os.environ['MD_CONSUMER_SCRIPT'],encoding='utf-8').read());print('CONSUMER_SYNTAX_OK')" || rc=1
else
  echo "UVPY_MISSING (对拍脚本语法校验 SKIP)"
fi

if [ "$rc" -eq 0 ]; then
  echo "ALL_WEBRTC_LIVE_SELFTESTS_PASS"
else
  echo "WEBRTC_LIVE_SELFTESTS_FAIL"
fi
exit "$rc"
