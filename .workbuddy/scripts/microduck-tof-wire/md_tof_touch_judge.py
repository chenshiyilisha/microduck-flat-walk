"""ToF 触点测试判据（单一权威纯函数，PC 上可直接跑 selftest）。

判的是「临时搭线时传感器有没有被找到 + 功能正不正常」，比焊后判据更严：
  1. 正对照 0x18/0x6A 必须在 i2c-3 应答（总线/扫描方法可信）
  2. 0x52 必须应答（传感器被识别）
  3. tofd.stream 应答 accepted=true 且 sensor 非空（驱动认出芯片型号）
  4. 收到结构完整的 tof.frame（rows*cols == len(distance_mm) == len(status) > 0）
  5. 可选：至少一帧 valid_count>0（前方有物时能测距）——不强制，空旷时帧仍流动属正常

铁律：UNVERIFIED != PASS、COLLECTED != PASS；判据独立于被测值；每条带负对照。
正对照缺一 => PRECONDITION_FAIL，绝不因 0x52 恰好出现就 PASS。
"""
import sys

# 与 md_tof_touch_board.py 一致：i2cdetect / i2c-dev 用 7-bit 地址。
# 数据手册 0x52 是 8-bit（含 R/W 位），7-bit = 0x29。旧版 0x52 与板上探测
# 同为错地址，两边错成一致 ⇒ 芯片真在线仍判 tof_absent（2026-12-03 实测踩坑）。
TOF_ADDR = "0x29"
TOF_BUS = "i2c-3"
POSITIVE_ADDRS = ("0x18", "0x6A")
STATUS_VALID = (5, 9)
EXPECTED_ZONES = 64  # VL53L5CX 8x8


def _addr_set(acked):
    return {"0x" + str(a)[2:].upper() for a in (acked or [])}


def judge_round(r):
    """判单轮采集。返回 dict(checks, tier)。FAIL > PRECONDITION_FAIL > UNVERIFIED > PASS。"""
    checks = {}
    acked = _addr_set(r.get("acked"))
    missing = [a for a in POSITIVE_ADDRS if a not in acked]
    if r.get("scan_error"):
        checks["bus"] = ("PRECONDITION_FAIL", "scan_error:" + str(r["scan_error"]))
    elif missing:
        checks["bus"] = ("PRECONDITION_FAIL", "positive_missing:" + ",".join(missing))
    else:
        checks["bus"] = ("PASS", "positive_ok")

    checks["tof_addr"] = ("PASS", "tof_present") if TOF_ADDR in acked else ("FAIL", "tof_absent")

    stream = r.get("stream")
    if not stream:
        checks["sensor"] = ("UNVERIFIED", "no_stream_answer" if not r.get("stream_error")
                            else "stream_error:" + str(r["stream_error"]))
    elif not stream.get("accepted"):
        checks["sensor"] = ("FAIL", "stream_not_accepted")
    elif not stream.get("sensor"):
        checks["sensor"] = ("FAIL", "sensor_none:" + str(stream.get("unavailable")))
    else:
        checks["sensor"] = ("PASS", "sensor=" + str(stream["sensor"]))

    frames = r.get("frames") or []
    good_frames = []
    for f in frames:
        rows, cols = f.get("rows", 0), f.get("cols", 0)
        nd, ns = len(f.get("distance_mm") or []), len(f.get("status") or [])
        if rows > 0 and cols > 0 and rows * cols == nd == ns:
            good_frames.append(f)
    if not frames:
        checks["frames"] = ("UNVERIFIED", "no_frame_collected")
    elif not good_frames:
        checks["frames"] = ("FAIL", "frame_shape_bad")
    else:
        checks["frames"] = ("PASS", "frames_ok:%d" % len(good_frames))

    seeing = [f for f in good_frames if f.get("valid_count", 0) > 0]
    checks["ranging"] = ("PASS", "valid_zones:%d" % max((f.get("valid_count", 0) for f in good_frames), default=0)) if seeing else (
        "UNVERIFIED", "no_valid_zone")

    order = {"FAIL": 4, "PRECONDITION_FAIL": 3, "UNVERIFIED": 2, "PASS": 1}
    core = [checks[k][0] for k in ("bus", "tof_addr", "sensor", "frames")]
    worst = max(core, key=lambda s: order[s])
    if worst == "PASS":
        tier = "FULL_PASS" if seeing else "SENSOR_OK_NO_TARGET"
    else:
        tier = worst
    return {"checks": checks, "tier": tier}


def judge_all(rounds):
    """多轮汇总：任一轮传感器层全绿即成功（触点可能不稳，边碰边试）。"""
    results = [judge_round(r) for r in (rounds or [])]
    if not results:
        return {"verdict": "UNVERIFIED", "detail": "no_rounds", "rounds": []}
    ok = [x for x in results if x["tier"] in ("FULL_PASS", "SENSOR_OK_NO_TARGET")]
    if ok:
        full = any(x["tier"] == "FULL_PASS" for x in ok)
        return {"verdict": "FULL_PASS" if full else "SENSOR_OK_NO_TARGET",
                "detail": "sensor_found_and_frames_flowing", "rounds": results}
    order = {"FAIL": 4, "PRECONDITION_FAIL": 3, "UNVERIFIED": 2}
    worst = max((x["tier"] for x in results), key=lambda s: order.get(s, 0))
    return {"verdict": worst, "detail": "sensor_not_confirmed", "rounds": results}


def _good_round():
    return {
        "acked": ["0x18", "0x6A", "0x29"],
        "scan_error": None,
        "stream": {"accepted": True, "sensor": "VL53L5CX", "rows": 8, "cols": 8, "hz": 15},
        "stream_error": None,
        "frames": [{"rows": 8, "cols": 8, "distance_mm": [500] * 64,
                    "status": [5] * 64, "valid_count": 64}],
    }


def _mut(fields):
    def apply(base):
        out = {k: (v[:] if isinstance(v, list) else dict(v) if isinstance(v, dict) else v)
               for k, v in base.items()}
        out.update(fields)
        return out
    return apply


TRIALS = (
    ("tof_absent", _mut({"acked": ["0x18", "0x6A"]}), "FAIL"),
    # 8-bit 写法 0x52 必须判缺席（7-bit 才是 0x29）——把这次踩的坑固化为负对照
    ("tof_addr_8bit_wrong", _mut({"acked": ["0x18", "0x6A", "0x52"]}), "FAIL"),
    ("positive_missing", _mut({"acked": ["0x18", "0x29"]}), "PRECONDITION_FAIL"),
    ("scan_error", _mut({"scan_error": "errno=13"}), "PRECONDITION_FAIL"),
    ("stream_not_accepted", _mut({"stream": {"accepted": False}}), "FAIL"),
    ("sensor_none", _mut({"stream": {"accepted": True, "sensor": None, "unavailable": "wrong_gen"}}), "FAIL"),
    ("no_stream", _mut({"stream": None}), "UNVERIFIED"),
    ("frame_shape_bad", _mut({"frames": [{"rows": 8, "cols": 8, "distance_mm": [1, 2], "status": [5]}]}), "FAIL"),
    ("no_frames", _mut({"frames": []}), "UNVERIFIED"),
    ("no_target_ok", _mut({"frames": [{"rows": 8, "cols": 8, "distance_mm": [0] * 64,
                                        "status": [255] * 64, "valid_count": 0}]}), "SENSOR_OK_NO_TARGET"),
)


def selftest():
    failures = []
    total = 0
    good = _good_round()
    total += 1
    if judge_all([good])["verdict"] != "FULL_PASS":
        failures.append("good case expected FULL_PASS")
    for name, mutate, expected in TRIALS:
        total += 1
        got = judge_all([mutate(good)])["verdict"]
        if got != expected:
            failures.append("%s expected %s got %s" % (name, expected, got))
    # 元负对照：把 tof_addr 判据换成恒 PASS，缺 0x29 必须被放行 => 证明测试敏感
    total += 1
    import md_tof_touch_judge as self
    original = self.judge_round
    try:
        def tampered(r):
            x = original(r)
            x["checks"]["tof_addr"] = ("PASS", "tampered")
            core = [x["checks"][k][0] for k in ("bus", "tof_addr", "sensor", "frames")]
            x["tier"] = "FULL_PASS" if all(s == "PASS" for s in core) else max(core)
            return x
        self.judge_round = tampered
        # judge_all 内部引用的是全局 judge_round，篡改后缺 0x29 应被放行
        v = self.judge_all([_mut({"acked": ["0x18", "0x6A"]})(good)])["verdict"]
        if v != "FULL_PASS":
            failures.append("meta_negative_control: tampered judge should let tof_absent pass, got %s" % v)
    finally:
        self.judge_round = original

    # 真数据负对照：用 2026-12-03 板上实抓的一轮（acked 只有 0x18/0x6A，
    # 但 tofd 认出 VL53L5CX、8x8 帧、10 个 valid zone）。探测地址 0x29 缺席时
    # 必须 FAIL；把 TOF_ADDR 临时改回错的 0x52 也必须让同一份真数据 FAIL。
    real_round = {
        "acked": ["0x18", "0x6A"],
        "scan_error": None,
        "stream": {"accepted": True, "sensor": "VL53L5CX", "rows": 8, "cols": 8, "hz": 15},
        "stream_error": None,
        "frames": [{"rows": 8, "cols": 8, "distance_mm": [8] * 64,
                    "status": [5] * 10 + [0] * 54, "valid_count": 10}],
    }
    total += 1
    if judge_all([real_round])["verdict"] != "FAIL":
        failures.append("real_20261203_no_0x29 should FAIL")
    total += 1
    # ⚠️ 用 globals() 改当前命名空间的 TOF_ADDR：judge_round 引用的是本模块的
    # 全局名；函数内 `import md_tof_touch_judge as self` 在 __main__ 运行时是
    # 第二次导入的独立副本，改 self.TOF_ADDR 不生效（2026-12-03 踩过）。
    saved_addr = globals()["TOF_ADDR"]
    try:
        globals()["TOF_ADDR"] = "0x29"
        real_with_0x29 = dict(real_round, acked=["0x18", "0x6A", "0x29"])
        if judge_all([real_with_0x29])["verdict"] != "FULL_PASS":
            failures.append("real_20261203_with_0x29 should FULL_PASS")
        globals()["TOF_ADDR"] = "0x52"  # 改坏成旧地址
        if judge_all([real_with_0x29])["verdict"] != "FAIL":
            failures.append("real_20261203_old_0x52_addr must FAIL (negative control)")
    finally:
        globals()["TOF_ADDR"] = saved_addr

    if failures:
        print("SELFTEST %d/%d FAIL" % (total - len(failures), total))
        for f in failures:
            print("  FAIL:", f)
        return 1
    print("SELFTEST %d/%d ALL_PASS" % (total, total))
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        sys.exit(selftest())
    import json
    try:
        rounds = json.load(sys.stdin)
    except Exception as exc:
        print(json.dumps({"verdict": "UNVERIFIED", "error": "bad_json:%s" % exc}))
        sys.exit(2)
    print(json.dumps(judge_all(rounds), ensure_ascii=False, indent=2))
