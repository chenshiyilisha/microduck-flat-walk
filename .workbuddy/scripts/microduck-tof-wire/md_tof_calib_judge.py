"""ToF 测距标定判据（单一权威纯函数，PC 直接 selftest，不连板）。

做什么：用「已知距离靶」的实测中心区测距 vs 真值，按 ST datasheet Table 21
（8x8 15Hz continuous）判精度，并从多个距离点最小二乘拟合 offset/scale 补偿。

边界（铁律见 .upstream/vl53l5cx-datasheet-20261203/SOURCE.md）：
  - tofd 只服务 tof.stream/head_imu.stream（main.rs:742 "and nothing else"），
    没有 ST ULD 的 NVM 标定 IPC ⇒ 本工具只做**应用层精度验证 + 补偿拟合**，
    不写传感器 NVM，不冒充工厂标定。
  - 真值由用户给定（外部输入），容差来自 datasheet（外部常量），实测来自传感器：
    三者独立，判据不从被测值自洽。
  - UNVERIFIED != PASS、COLLECTED != PASS；每条判据带负对照。

tier 优先级: FAIL > PRECONDITION_FAIL > UNVERIFIED > PASS
"""
import statistics

# ---- datasheet 8x8 15Hz continuous 常量（唯一权威，勿就地改）----
ROWS = COLS = 8
ZONE_COUNT = ROWS * COLS
CENTER_LO, CENTER_HI = 2, 6          # 中心 4x4 = row/col [2,6)；inner zone 的保守取法
STATUS_VALID = (5, 9)               # lib.rs:84 STATUS_VALID
NEAR_MAX_MM = 200                   # Table 21 近档 20-200mm
ACC_NEAR_ABS_MM = 15.0              # Table 21: 20-200mm 8x8 ±15mm
FAR_PCT = {                         # Table 21: 201-4000mm 8x8 15Hz
    ("white", "dark"): 0.05,
    ("white", "ambient"): 0.08,
    ("gray", "dark"): 0.05,
    ("gray", "ambient"): 0.11,
}
RANGE_MAX_INNER_MM = {              # Table 17/18, 8x8 15Hz, inner zone, typical
    ("white", "dark"): 3500,
    ("white", "ambient"): 1100,
    ("gray", "dark"): 1300,
    ("gray", "ambient"): 800,
}
MIN_SAMPLES = 4                     # 中心 16 区中至少 4 区有效，中位数才有点意义
_TIER_RANK = {"PASS": 0, "UNVERIFIED": 1, "PRECONDITION_FAIL": 2, "FAIL": 3}


def _worse(a, b):
    return a if _TIER_RANK[a] >= _TIER_RANK[b] else b


def _key(target, ambient):
    return (str(target or "").lower(), str(ambient or "").lower())


def tolerance_mm(true_mm, target, ambient):
    """返回该真值点的允许误差(mm)；None 表示超规格/参数非法，不可判。"""
    if not isinstance(true_mm, (int, float)) or isinstance(true_mm, bool):
        return None
    if true_mm < 20 or true_mm > 4000:
        return None
    k = _key(target, ambient)
    if k not in FAR_PCT:
        return None
    if true_mm <= NEAR_MAX_MM:
        return ACC_NEAR_ABS_MM
    return FAR_PCT[k] * float(true_mm)


def range_max_mm(target, ambient):
    return RANGE_MAX_INNER_MM.get(_key(target, ambient))


def valid_frame(f):
    if not isinstance(f, dict):
        return False
    dist, status = f.get("distance_mm") or [], f.get("status") or []
    return (f.get("rows") == ROWS and f.get("cols") == COLS
            and len(dist) == ZONE_COUNT and len(status) == ZONE_COUNT)


def center_samples(frames, range_cap):
    """所有帧中心 4x4 的有效距离样本（status 合法 + dist>0 + 不超量程）。"""
    out = []
    for f in frames:
        if not valid_frame(f):
            continue
        dist, status = f["distance_mm"], f["status"]
        for r in range(CENTER_LO, CENTER_HI):
            for c in range(CENTER_LO, CENTER_HI):
                i = r * COLS + c
                d, s = dist[i], status[i]
                if (s in STATUS_VALID and isinstance(d, (int, float))
                        and 0 < d <= range_cap):
                    out.append(float(d))
    return out


def judge_point(point):
    """判单个已知距离点。point = {true_mm,target,ambient,frames:[...],temp_c?}。"""
    checks = {}
    frames = point.get("frames") or []
    good = [f for f in frames if valid_frame(f)]
    if not good:
        checks["frames"] = ("PRECONDITION_FAIL", "no_valid_frame")
        return _finalize(checks, point)

    true_mm = point.get("true_mm")
    target, ambient = point.get("target"), point.get("ambient")
    tol = tolerance_mm(true_mm, target, ambient)
    cap = range_max_mm(target, ambient)
    if tol is None or cap is None:
        checks["truth"] = ("UNVERIFIED", "no_or_out_of_spec_truth")
        return _finalize(checks, point)

    if float(true_mm) > cap:
        checks["range"] = ("PRECONDITION_FAIL",
                           "truth_beyond_range:%g>%g" % (true_mm, cap))
        return _finalize(checks, point)

    samples = center_samples(good, cap)
    if len(samples) < MIN_SAMPLES:
        checks["samples"] = ("UNVERIFIED", "too_few_valid_zones:%d" % len(samples))
        return _finalize(checks, point)

    measured = statistics.median(samples)
    err = measured - float(true_mm)
    checks["frames"] = ("PASS", "valid_frames:%d" % len(good))
    checks["samples"] = ("PASS", "valid_zones:%d" % len(samples))
    checks["accuracy"] = (("PASS" if abs(err) <= tol else "FAIL"),
                          "err=%+.2fmm tol=%.2fmm (%.0f%%)" %
                          (err, tol, 100 * tol / float(true_mm)))
    return _finalize(checks, point, measured=measured, err_mm=err, tol_mm=tol,
                     samples=len(samples), valid_frames=len(good))


def _finalize(checks, point, **extra):
    core = [checks[k][0] for k in ("frames", "samples", "accuracy", "truth", "range") if k in checks]
    tier = "PASS"
    for st in core:
        tier = _worse(tier, st)
    out = {"tier": tier, "checks": checks, "true_mm": point.get("true_mm"),
           "target": point.get("target"), "ambient": point.get("ambient")}
    out.update(extra)
    return out


def fit_compensation(points):
    """多点最小二乘 measured = a*true + b；返回补偿 scale/offset 与残差。
    points = [{true_mm, measured_mm}, ...] 至少 2 点，来自 judge_point 的输出。
    """
    pairs = []
    for p in points or []:
        t, m = p.get("true_mm"), p.get("measured_mm")
        if isinstance(t, (int, float)) and isinstance(m, (int, float)):
            pairs.append((float(t), float(m)))
    if len(pairs) < 2:
        return {"ok": False, "reason": "need_at_least_2_points"}
    n = len(pairs)
    sx = sum(t for t, _ in pairs)
    sy = sum(m for _, m in pairs)
    sxx = sum(t * t for t, _ in pairs)
    sxy = sum(t * m for t, m in pairs)
    den = n * sxx - sx * sx
    if abs(den) < 1e-9:
        return {"ok": False, "reason": "degenerate_true_values"}
    a = (n * sxy - sx * sy) / den
    b = (sy - a * sx) / n
    residuals = [m - (a * t + b) for t, m in pairs]
    return {"ok": True, "scale": a, "offset_mm": b,
            "residuals_mm": residuals,
            "max_abs_residual_mm": max(abs(x) for x in residuals),
            "n_points": n,
            "compensate": "true_est = (measured - offset_mm) / scale"}


def _frame(true_mm, measured_mm, n=16):
    """造一帧：中心 4x4 填 measured，其余 status=255（no target）。"""
    dist = [0] * ZONE_COUNT
    status = [255] * ZONE_COUNT
    for r in range(CENTER_LO, CENTER_HI):
        for c in range(CENTER_LO, CENTER_HI):
            i = r * COLS + c
            dist[i] = int(measured_mm)
            status[i] = 5
    return {"rows": ROWS, "cols": COLS, "distance_mm": dist, "status": status}


def _point(true, measured, target="white", ambient="dark", nframes=3):
    return {"true_mm": true, "target": target, "ambient": ambient,
            "frames": [_frame(true, measured) for _ in range(nframes)]}


def selftest():
    """含正/负对照；故意改坏必须变红。"""
    cases = []

    def ck(name, cond, detail=""):
        cases.append((name, bool(cond), detail))

    # 正对照：500mm 白靶暗光，实测 505mm → err 5mm < 25mm(5%) → PASS
    r = judge_point(_point(500, 505))
    ck("white_dark_500mm_pass", r["tier"] == "PASS", str(r.get("checks")))

    # 近档：100mm 实测 112 → err 12 < 15 → PASS；120 → err 20 > 15 → FAIL
    ck("near_abs_tol_pass", judge_point(_point(100, 112))["tier"] == "PASS")
    ck("near_abs_tol_fail", judge_point(_point(100, 120))["tier"] == "FAIL")

    # 靶色/光照档不同容差：500mm 灰靶环境光实测 565mm → err 65 < 55? → FAIL
    ck("gray_ambient_tol", judge_point(_point(500, 565, "gray", "ambient"))["tier"] == "FAIL")
    ck("gray_ambient_within", judge_point(_point(500, 550, "gray", "ambient"))["tier"] == "PASS")

    # 负对照：实测严重偏离 → FAIL
    ck("far_error_fail", judge_point(_point(500, 700))["tier"] == "FAIL")

    # 负对照：无真值 → UNVERIFIED（不是 PASS 也不是 FAIL）
    ck("no_truth_unverified",
       judge_point({"frames": [_frame(500, 505)], "target": "white", "ambient": "dark"})["tier"] == "UNVERIFIED")

    # 负对照：真值超量程 → PRECONDITION_FAIL
    ck("beyond_range_precond",
       judge_point(_point(1500, 1505, "gray", "ambient"))["tier"] == "PRECONDITION_FAIL")

    # 负对照：帧结构坏 → PRECONDITION_FAIL
    badf = _point(500, 505)
    badf["frames"] = [{"rows": 8, "cols": 8, "distance_mm": [1, 2], "status": [5, 5]}]
    ck("bad_frame_precond", judge_point(badf)["tier"] == "PRECONDITION_FAIL")

    # 负对照：有效中心区不足 → UNVERIFIED（把中心全设 no-target）
    few = _point(500, 505)
    for f in few["frames"]:
        for r in range(CENTER_LO, CENTER_HI):
            for c in range(CENTER_LO, CENTER_HI):
                f["status"][r * COLS + c] = 255
    ck("too_few_unverified", judge_point(few)["tier"] == "UNVERIFIED")

    # 负对照：status 非法(6) 不算有效样本 → UNVERIFIED
    badst = _point(500, 505)
    for f in badst["frames"]:
        for r in range(CENTER_LO, CENTER_HI):
            for c in range(CENTER_LO, CENTER_HI):
                f["status"][r * COLS + c] = 6
    ck("bad_status_unverified", judge_point(badst)["tier"] == "UNVERIFIED")

    # 拟合：两点 (500,505),(1000,1012) → a≈1.014, b≈-2；残差应很小
    fit = fit_compensation([
        {"true_mm": 500, "measured_mm": 505},
        {"true_mm": 1000, "measured_mm": 1012},
    ])
    ck("fit_ok", fit.get("ok") and abs(fit["scale"] - 1.014) < 0.01
       and fit["max_abs_residual_mm"] < 1.0, str(fit))
    ck("fit_need_2", fit_compensation([{"true_mm": 500, "measured_mm": 505}])["ok"] is False)

    # 元负对照：把 8x8 近档容差改成 4x4/autonomous 的大值 → 近档 120mm 应被误放行
    saved = globals()["ACC_NEAR_ABS_MM"]
    try:
        globals()["ACC_NEAR_ABS_MM"] = 30.0
        ck("meta_tolerance_guard", judge_point(_point(100, 120))["tier"] == "PASS")
    finally:
        globals()["ACC_NEAR_ABS_MM"] = saved

    failed = [n for n, ok, _ in cases if not ok]
    for n, ok, detail in cases:
        print(("PASS " if ok else "FAIL ") + n + ("  " + detail if detail and not ok else ""))
    print("%d/%d" % (len(cases) - len(failed), len(cases)))
    return 1 if failed else 0


if __name__ == "__main__":
    import json
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        sys.exit(selftest())
    raw = sys.stdin.read()
    try:
        obj = json.loads(raw)
    except Exception as exc:
        print(json.dumps({"error": "bad_json:%s" % exc}))
        sys.exit(2)
    if isinstance(obj, dict) and "points" in obj:
        print(json.dumps(fit_compensation(obj["points"]), ensure_ascii=False, indent=2))
    elif isinstance(obj, dict):
        print(json.dumps(judge_point(obj), ensure_ascii=False, indent=2))
    else:
        print(json.dumps({"error": "expect_point_or_points"}))
        sys.exit(2)
