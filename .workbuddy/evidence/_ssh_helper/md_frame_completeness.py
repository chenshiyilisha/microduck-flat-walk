#!/usr/bin/env python3
"""Fail-closed per-frame telemetry completeness gate (OpenLoong DataLogger::finishLine pattern).

First-hand basis: loongOpen/OpenLoong-Dyn-Control `common/data_logger.cpp`
(blob 2873968595350710:22-33,53-56,114-122): declare every item + length via
addIterm(), clear presence flags each cycle via startNewLine(), and in finishLine()
throw std::runtime_error if ANY declared item was not recorded -- a partial row is
never written. Borrowed ONLY at this telemetry/evidence layer; not the C++ MPC/WBC.

Difference vs. missing: `None` on a nullable field is a measured "no return"
(e.g. ToF center_min_m with all-invalid grid); `None` on a required field is a
missing sample and is rejected. Stale frames (age_s > max_age_s) are rejected.

CLI:
  python md_frame_completeness.py --selftest [--json]
  python md_frame_completeness.py --check <frames.json> [--json]
"""
import argparse
import json
import math
import os
import sys
import tempfile

TOF_MAX_AGE_S = 0.25  # same as md_perception_decision_bridge.py TOF_MAX_AGE_S


class FrameIncompleteError(ValueError):
    """Raised when a declared frame field is missing, malformed, or stale."""


def _type_ok(v, spec):
    if spec is int:
        return isinstance(v, int) and not isinstance(v, bool)
    if spec is float:
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))
    if spec is bool:
        return isinstance(v, bool)
    return isinstance(v, spec)


def validate_frame(frame, schema, index=0):
    """Return frame unchanged if complete; else raise FrameIncompleteError."""
    name = schema["name"]
    if not isinstance(frame, dict):
        raise FrameIncompleteError("%s[%d]: frame is not an object" % (name, index))
    for field, spec in schema["fields"].items():
        nullable = False
        if isinstance(spec, tuple) and len(spec) == 2 and spec[1] is True:
            spec, nullable = spec[0], True
        if field not in frame:
            raise FrameIncompleteError("%s[%d]: missing declared field %r" % (name, index, field))
        v = frame[field]
        if v is None:
            if nullable:
                continue
            raise FrameIncompleteError("%s[%d]: required field %r is None" % (name, index, field))
        if not _type_ok(v, spec):
            raise FrameIncompleteError("%s[%d]: bad type/value for %r" % (name, index, field))
    max_age = schema.get("max_age_s")
    if max_age is not None:
        age = frame.get("age_s")
        if not isinstance(age, (int, float)) or isinstance(age, bool) or not math.isfinite(age):
            raise FrameIncompleteError("%s[%d]: age_s not finite" % (name, index))
        if age < 0 or age > max_age:
            raise FrameIncompleteError("%s[%d]: age_s=%.4f outside [0,%.4f]" % (name, index, age, max_age))
    extra = schema.get("cross_check")
    if extra is not None:
        extra(frame, schema, index)
    return frame


def _tof_cross(frame, schema, index):
    r, v = frame["ranges_mm"], frame["valid"]
    if len(r) != 64 or len(v) != 64:
        raise FrameIncompleteError("%s[%d]: ranges_mm/valid must be 64 cells" % (schema["name"], index))
    if any(not _type_ok(x, float) for x in r):
        raise FrameIncompleteError("%s[%d]: non-finite range" % (schema["name"], index))
    if any(x not in (0, 1) for x in v):
        raise FrameIncompleteError("%s[%d]: valid mask must be 0/1" % (schema["name"], index))
    if frame["valid_count"] != sum(v):
        raise FrameIncompleteError("%s[%d]: valid_count != sum(valid)" % (schema["name"], index))


TOF_FRAME_SCHEMA = {
    "name": "tof_frame",
    "max_age_s": TOF_MAX_AGE_S,
    "fields": {
        "seq": int,
        "freshness": str,
        "zones": dict,
        "decision": str,
        "age_s": float,
        "ranges_mm": list,
        "valid": list,
        "valid_count": int,
        "center_min_m": (float, True),  # nullable: measured "no valid centre return"
        "status_hist": dict,
    },
    "cross_check": _tof_cross,
}


class FrameWriter:
    """Buffer frames, validate every one, then write atomically only if all pass."""

    def __init__(self, schema):
        self.schema = schema
        self.frames = []

    def add(self, frame):
        validate_frame(frame, self.schema, len(self.frames))
        self.frames.append(frame)

    def flush(self, path):
        # Re-validate all before touching disk: no partial/stale evidence file.
        for i, f in enumerate(self.frames):
            validate_frame(f, self.schema, i)
        d = os.path.dirname(os.path.abspath(path))
        os.makedirs(d, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".frame_", suffix=".tmp", dir=d)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"schema": self.schema["name"], "frames": self.frames},
                          fh, ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        return len(self.frames)


def _valid_tof(age_s=0.10, seq=9):
    return {"seq": seq, "freshness": "fresh", "zones": {"near_center": 1000},
            "decision": "IDLE", "age_s": age_s, "ranges_mm": [1000] * 64,
            "valid": [1] * 64, "valid_count": 64, "center_min_m": 1.0,
            "status_hist": {"5": 64}}


def selftest():
    checks = []

    def ck(name, ok, desc):
        checks.append({"name": name, "ok": bool(ok), "desc": desc})

    def rejects(frame, label):
        try:
            validate_frame(frame, TOF_FRAME_SCHEMA)
            return False
        except FrameIncompleteError:
            return True

    ck("valid_frame", validate_frame(_valid_tof(), TOF_FRAME_SCHEMA)["seq"] == 9, "全字段有效帧通过")
    ck("boundary_age_025", validate_frame(_valid_tof(0.25), TOF_FRAME_SCHEMA)["age_s"] == 0.25,
       "age_s=0.25 边界通过")
    f = _valid_tof(); del f["age_s"]
    ck("neg_missing_field", rejects(f, "missing"), "缺声明字段拒收")
    f = _valid_tof(); f["age_s"] = None
    ck("neg_none_required", rejects(f, "none"), "必填字段 None 拒收")
    ck("neg_stale_age", rejects(_valid_tof(0.30), "stale"), "age_s=0.30>0.25 拒收")
    ck("neg_negative_age", rejects(_valid_tof(-0.01), "negative"), "age_s<0 拒收")
    ck("neg_nan_age", rejects(_valid_tof(float("nan")), "nan"), "age_s=NaN 拒收")
    f = _valid_tof(); f["seq"] = True
    ck("neg_bool_as_int", rejects(f, "bool"), "bool 冒充 int 拒收")
    f = _valid_tof(); f["ranges_mm"] = [1000] * 63
    ck("neg_short_grid", rejects(f, "short"), "63 格 ToF 网格拒收")
    f = _valid_tof(); f["valid_count"] = 63
    ck("neg_count_mismatch", rejects(f, "count"), "valid_count 与 valid 不符拒收")
    f = _valid_tof(); f["valid"][0] = 2
    ck("neg_bad_mask", rejects(f, "mask"), "valid 非 0/1 拒收")
    f = _valid_tof(); f["center_min_m"] = None
    ck("nullable_measured_none", validate_frame(f, TOF_FRAME_SCHEMA)["center_min_m"] is None,
       "全无效网格的 center_min_m=None 是合法测量")

    w = FrameWriter(TOF_FRAME_SCHEMA)
    for i in range(3):
        w.add(_valid_tof(0.05 + 0.01 * i, i))
    w2 = FrameWriter(TOF_FRAME_SCHEMA)
    w2.add(_valid_tof())
    bad = _valid_tof(); bad["valid_count"] = 99
    try:
        w2.add(bad)
        neg_add = False
    except FrameIncompleteError:
        neg_add = True
    ck("writer_atomic_ok", w.flush(os.path.join(tempfile.gettempdir(), "md_frame_ck.json")) == 3,
       "全帧有效原子落盘")
    missing_path = os.path.join(tempfile.gettempdir(), "md_frame_neg_should_not_exist.json")
    if os.path.exists(missing_path):
        os.remove(missing_path)
    w3 = FrameWriter(TOF_FRAME_SCHEMA)
    w3.add(_valid_tof()); w3.frames.append(bad)
    try:
        w3.flush(missing_path)
        neg_flush = False
    except FrameIncompleteError:
        neg_flush = True
    ck("neg_writer_reject_add", neg_add, "写盘器 add 阶段拒收半帧")
    ck("neg_writer_no_partial_file", neg_flush and not os.path.exists(missing_path),
       "任一半帧→整批拒写、不产生证据文件")
    passed = sum(1 for c in checks if c["ok"])
    return {"selftest": {"passed": passed, "total": len(checks),
                         "ok": passed == len(checks), "checks": checks}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--check", help="JSON file with a list of frames (or {frames:[...]})")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        r = selftest()
    elif a.check:
        d = json.load(open(a.check, encoding="utf-8"))
        frames = d["frames"] if isinstance(d, dict) and "frames" in d else d
        if not isinstance(frames, list):
            frames = [frames]
        errs = []
        for i, f in enumerate(frames):
            try:
                validate_frame(f, TOF_FRAME_SCHEMA, i)
            except FrameIncompleteError as e:
                errs.append(str(e))
        r = {"check": {"frames": len(frames), "errors": errs, "ok": not errs}}
    else:
        ap.error("choose --selftest or --check")
        return
    if a.json:
        print(json.dumps(r, ensure_ascii=False, separators=(",", ":")))
    elif "selftest" in r:
        st = r["selftest"]
        for c in st["checks"]:
            print("[%s] %s" % ("PASS" if c["ok"] else "FAIL", c["name"]))
        print("SELFTEST %d/%d %s" % (st["passed"], st["total"], "ALL_PASS" if st["ok"] else "FAIL"))
    else:
        c = r["check"]
        print("FRAME_CHECK %s frames=%d errors=%s" % (
            "OK" if c["ok"] else "FAIL", c["frames"], c["errors"][:3]))
    sys.exit(0 if (r.get("selftest") or r.get("check"))["ok"] else 1)


if __name__ == "__main__":
    main()
