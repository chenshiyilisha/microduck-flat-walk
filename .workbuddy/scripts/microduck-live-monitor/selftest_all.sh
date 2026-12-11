#!/usr/bin/env bash
# 真机状态监测工具链一键自检：判据负对照 + mock 抓取→判读→判据闭环 + 静态守卫
set -o pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
PY="${PY:-$ROOT/microduck-software/.venv-mjlab/Scripts/python.exe}"
H="$ROOT/microduck-software/tools/hd1910"
FAILED=0

echo "== 1. 判据 selftest（含 neg 改坏必红）=="
"$PY" "$HERE/md_monitor_judge.py" --selftest || FAILED=1

echo "== 2. 离线闭环：mock 抓取 → 判读 → 判据 =="
TMPD="$(mktemp -d)"
"$PY" "$H/capture_live.py" --source mock --out "$TMPD/m.ndjson" --health-out "$TMPD/h.json" >/dev/null 2>&1 || { echo "CAPTURE_FAIL"; FAILED=1; }
"$PY" "$H/verify_capture.py" --monitor "$TMPD/m.ndjson" --health "$TMPD/h.json" > "$TMPD/report.txt" 2>&1 || { echo "VERIFY_FAIL"; FAILED=1; }
grep -q "health RPC 形状正确" "$TMPD/report.txt" || { echo "REPORT_MISSING_HEALTH_OK"; FAILED=1; }
"$PY" "$HERE/md_monitor_judge.py" "$TMPD/m.ndjson" --health "$TMPD/h.json" > "$TMPD/verdict.json" 2>&1 || { echo "JUDGE_NOT_PASS"; FAILED=1; }
grep -q '"verdict": "PASS"' "$TMPD/verdict.json" || { echo "VERDICT_NOT_PASS"; FAILED=1; }
echo "  mock verdict: $(grep '"verdict"' "$TMPD/verdict.json" | head -1)"

echo "== 3. 负对照：删 gravity → 必须 FAIL =="
"$PY" - "$TMPD/m.ndjson" <<'PY' || FAILED=1
import json, sys
p = sys.argv[1]
rows = [json.loads(x) for x in open(p, encoding="utf-8") if x.strip()]
for r in rows: r["safety"].pop("gravity", None)
open(p, "w", encoding="utf-8").write("\n".join(json.dumps(r) for r in rows) + "\n")
PY
"$PY" "$HERE/md_monitor_judge.py" "$TMPD/m.ndjson" --health "$TMPD/h.json" > "$TMPD/neg.json" 2>&1
if grep -q '"verdict": "FAIL"' "$TMPD/neg.json"; then echo "  neg_no_gravity -> FAIL ok"; else echo "  NEG_CONTROL_BROKEN"; FAILED=1; fi

echo "== 4. 静态守卫：只读探针不含写命令/口令不写盘 =="
if grep -nE 'exec_command\([^)]*(systemctl (start|stop|restart|enable|disable)|chpasswd|>\s*/(etc|opt|var))' "$HERE/md_machine_probe.py" "$HERE/md_health_probe.py"; then
  echo "GUARD_FAIL: 探针含写操作"; FAILED=1
fi
for f in md_machine_probe.py md_health_probe.py; do
  grep -q 'MD_SSH_PASS' "$HERE/$f" || { echo "GUARD_FAIL: $f 未用 MD_SSH_PASS 环境变量"; FAILED=1; }
  grep -q 'EXPECTED_FP' "$HERE/$f" || { echo "GUARD_FAIL: $f 无指纹锚"; FAILED=1; }
done
grep -q 'MD_HOST' "$HERE/md_machine_probe.py" && grep -q 'MD_HOST' "$HERE/md_health_probe.py" || { echo "GUARD_FAIL: MD_HOST 覆盖缺失"; FAILED=1; }
echo "  guards ok"

"$PY" - "$TMPD" <<'PY' >/dev/null 2>&1 || true
import shutil, sys
shutil.rmtree(sys.argv[1], ignore_errors=True)
PY

echo "SELFTEST_ALL_RC=$FAILED"
exit "$FAILED"
