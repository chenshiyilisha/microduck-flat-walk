#!/usr/bin/env bash
# 方向性阻力判据链一键自检：判据正例/反例/负对照失败/样本不足/起点漂移/姿态指纹/CLI真跑/元负对照。
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="${PY:-python}"
if ! command -v "$PY" >/dev/null 2>&1; then
  PY="$(command -v python3 || command -v python)"
fi
export HERE PY
FAILED=0

echo "== 判据函数自检 =="
"$PY" - <<'PY' || FAILED=1
import importlib.util, os, sys, tempfile

path = os.path.join(os.environ["HERE"], "md_dir_drag_judge.py")

def load(name, src):
    spec = importlib.util.spec_from_file_location(name, src)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

j = load("judge", path)

def one(up, dn, pos):
    return {"label": "t", "pos0": pos,
            "up": [{"moved": -19, "peak_cur": up}],
            "down": [{"moved": 197, "peak_cur": dn}]}

def group(up, dn, n=3, pos=902, drift=0):
    return [one(up, dn, pos + i * drift) for i in range(n)]

def bundle(base, inter, restore, iname="cable"):
    return {"groups": {"baseline": base, iname: inter, "restore": restore}}

checks = []
def check(name, cond, detail=""):
    checks.append((name, bool(cond), detail))

# 1. 正常：干预把 H 降到 20%，负对照回基线
b = bundle(group(500, 200), group(560, 500), group(500, 200))
r = j.judge_bundle(b)
check("main_cause_detected", r["interventions"]["cable"]["status"] == "MAIN_CAUSE", str(r["interventions"]))
check("negative_control_pass", r["negative_control_ok"] is True)

# 2. 反例：干预几乎没降 -> 非主因
b = bundle(group(500, 200), group(480, 200), group(500, 200))
r = j.judge_bundle(b)
check("not_cause", r["interventions"]["cable"]["status"] == "NOT_CAUSE", str(r["interventions"]))

# 3. 部分贡献
b = bundle(group(500, 200), group(400, 260), group(500, 200))  # H=140 ratio .467
r = j.judge_bundle(b)
check("partial_contribution", r["interventions"]["cable"]["status"] == "PARTIAL_CONTRIBUTION", str(r["interventions"]))

# 4. 负对照失败：干预看似有效，但恢复后没回基线 -> INVALID
b = bundle(group(500, 200), group(560, 500), group(300, 200))  # restore H=100 ratio .33
r = j.judge_bundle(b)
check("bad_negative_control_rejected", r["interventions"]["cable"]["status"] == "INVALID_NEGATIVE_CONTROL", str(r["negative_control_ratio"]))

# 5. 样本不足
b = bundle(group(500, 200, n=2), group(560, 500), group(500, 200))
r = j.judge_bundle(b)
check("too_few_cycles", r["status"] == "UNVERIFIED" and r["baseline"]["reason"] == "TOO_FEW_CYCLES")

# 6. 起点漂移
b = bundle(group(500, 200, drift=20), group(560, 500), group(500, 200))
r = j.judge_bundle(b)
check("pos0_drift", r["status"] == "UNVERIFIED" and r["baseline"]["reason"] == "POS0_DRIFT")

# 7. 缺方向数据（不能拿 0 顶替）
bad = group(500, 200)
bad[1]["down"] = []
b = bundle(bad, group(560, 500), group(500, 200))
r = j.judge_bundle(b)
check("missing_direction", r["status"] == "UNVERIFIED" and r["baseline"]["reason"] == "MISSING_DIRECTION")

# 8. 基线本身无方向不对称 -> 无区分力
b = bundle(group(60, 30), group(60, 30), group(60, 30))
r = j.judge_bundle(b)
check("no_discrimination", r["status"] == "INCONCLUSIVE_NO_DISCRIMINATION")

# 9. 缺基线
r = j.judge_bundle({"groups": {"cable": group(500, 200)}})
check("no_baseline", r["status"] == "UNVERIFIED" and r["reason"] == "NO_BASELINE")

# 10. 姿态指纹
flat = j.judge_pose([{"pose": 902, "H": 100}, {"pose": 1050, "H": 105}, {"pose": 1200, "H": 95}])
check("pose_flat", flat["verdict"] == "DIRECTION_DRAG_DOMINANT", str(flat))
sinus = j.judge_pose([{"pose": 902, "H": 20}, {"pose": 1050, "H": 150}, {"pose": 1200, "H": 5}])
check("pose_sin", sinus["verdict"] == "POSE_DEPENDENT_GRAVITY_VISIBLE", str(sinus))
check("pose_too_few", j.judge_pose([{"pose": 902, "H": 100}])["status"] == "UNVERIFIED")

# 11. 元负对照：把负对照判据改坏后，第 4 例必须翻绿（说明该例真的在测负对照）
patched = os.path.join(tempfile.gettempdir(), "md_dir_drag_judge_meta_bad.py")
src = open(path, "r", encoding="utf-8").read()
old = "neg_ok = (neg_ratio is not None and RESTORE_LO <= neg_ratio <= RESTORE_HI)"
new = "neg_ok = True  # META NEGATIVE CONTROL"
assert old in src, "meta patch anchor missing"
open(patched, "w", encoding="utf-8").write(src.replace(old, new))
mbad = load("meta_bad", patched)
r2 = mbad.judge_bundle(bundle(group(500, 200), group(560, 500), group(300, 200)))
check("meta_negative_control", r2["interventions"]["cable"]["status"] == "MAIN_CAUSE",
      "改坏负对照后必须翻绿，否则该断言是假绿")
os.remove(patched)

for name, ok, detail in checks:
    print(("PASS " if ok else "FAIL ") + name + ((" | " + detail) if (detail and not ok) else ""))
print("JUDGE_CHECKS=%d/%d" % (sum(1 for _, ok, _ in checks if ok), len(checks)))
sys.exit(0 if all(ok for _, ok, _ in checks) else 1)
PY

echo "== CLI 真跑（含多个 JSON 合并）=="
TMPD="$(mktemp -d)"
export TMPD
"$PY" - <<'PY' || FAILED=1
import json, os
here = os.environ["HERE"]
def one(up, dn, pos):
    return {"label": "t", "pos0": pos,
            "up": [{"moved": -19, "peak_cur": up}],
            "down": [{"moved": 197, "peak_cur": dn}]}
def group(up, dn):
    return [one(up, dn, 902) for _ in range(3)]
out = os.environ.get("TMPD", "")
d = os.environ.get("TMPD", "")
# 分两个文件写，验证 CLI 能合并 groups
json.dump({"groups": {"baseline": group(500, 200)}}, open(os.path.join(d, "a.json"), "w"))
json.dump({"groups": {"cable": group(560, 500), "restore": group(500, 200)}},
          open(os.path.join(d, "b.json"), "w"))
PY
"$PY" "$HERE/md_dir_drag_judge.py" "$TMPD/a.json" "$TMPD/b.json" > "$TMPD/out.json"
if grep -q '"status": "MAIN_CAUSE"' "$TMPD/out.json"; then
  echo "PASS cli_real_run"
else
  echo "FAIL cli_real_run"; FAILED=1
fi
"$PY" - <<'PY'
import os
d = os.environ["TMPD"]
for name in os.listdir(d):
    os.remove(os.path.join(d, name))
os.rmdir(d)
PY

echo "== 静态守卫（不做绝对力矩换算 / 不写死 selftest 开关）=="
if grep -nE '0\.0980665|0\.74 ?\*|1\.471' "$HERE/md_dir_drag_judge.py"; then
  echo "GUARD_FAIL: 判据脚本出现电流->力矩绝对换算常量"; FAILED=1
else
  echo "PASS no_absolute_torque_conversion"
fi
if grep -n -- '--selftest' "$HERE/md_dir_drag_judge.py" "$HERE/md_dir_sweep.py"; then
  echo "GUARD_FAIL: 源码含 selftest 字面"; FAILED=1
else
  echo "PASS no_selftest_literal"
fi

echo "SELFTEST_ALL_RC=$FAILED"
exit "$FAILED"
