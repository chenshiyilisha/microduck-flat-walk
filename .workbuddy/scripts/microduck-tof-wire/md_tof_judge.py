"""ToF 焊后验证判据：单一权威纯函数。可在 PC 上直接跑 selftest。

铁律：UNVERIFIED != PASS、COLLECTED != PASS；判据独立于被测值；每条带负对照。
关键防呆：正对照 0x18/0x6A 缺一 => PRECONDITION_FAIL（扫描方法不可信），
绝不因为目标 0x52 恰好出现就 PASS；缺证据 => UNVERIFIED，不冒充 FAIL/PASS。
"""
import re
import sys

# ---- 单一权威常量（判据与自检共用，不写死数量）----
TOF_ADDR = "0x52"                 # ST ULD / tofd 问的 8-bit unshifted 写地址
TOF_BUS = "i2c-3"                 # D1 版 HAT J5 所在总线
POSITIVE_ADDRS = ("0x18", "0x6A")  # 板载 aic3104 codec + LSM6DSV16X IMU
LOG_FAILURE_MARKER = "nothing answered at 0x52"
VIN_MIN_V, VIN_MAX_V = 3.0, 5.5   # 同款 generic V2 标称 3-5V，留小余量
SCAN_LINE_RE = re.compile(r"^\s*(i2c-\d+)\s*->\s*(.+?)\s*$")
SERVICE_RUNNING_RE = re.compile(r"Active:\s*active \(running\)")


def parse_scan_output(text):
    """只认 'i2c-N -> 0xXX,0xYY' 行，提取每条总线应答地址集合（大写归一）。"""
    result = {}
    for line in (text or "").splitlines():
        m = SCAN_LINE_RE.match(line)
        if not m:
            continue
        # 🔴 只大写十六进制数字部分：a.upper() 会把 '0x18' 变成 '0X18'，
        # 与 POSITIVE_ADDRS 的 '0x18' 大小写不等 => 正对照恒缺、假 PRECONDITION_FAIL。
        addrs = {"0x" + a[2:].upper() for a in re.findall(r"0x[0-9a-fA-F]{2}", m.group(2))}
        result[m.group(1)] = addrs
    return result


def judge_scan(parsed):
    """正对照 -> 目标。返回 dict(status, detail, acked)。"""
    bus_addrs = parsed.get(TOF_BUS)
    if bus_addrs is None:
        return {"status": "PRECONDITION_FAIL", "detail": "missing_bus:" + TOF_BUS, "acked": []}
    missing = [a for a in POSITIVE_ADDRS if a not in bus_addrs]
    if missing:
        return {"status": "PRECONDITION_FAIL",
                "detail": "positive_missing:" + ",".join(missing),
                "acked": sorted(bus_addrs)}
    if TOF_ADDR not in bus_addrs:
        return {"status": "FAIL", "detail": "tof_absent:" + TOF_ADDR,
                "acked": sorted(bus_addrs)}
    return {"status": "PASS", "detail": "positive_ok+tof_present",
            "acked": sorted(bus_addrs)}


def judge_tofd_log(text):
    """日志必须抓到 tofd 行且无失败标记；空文本 UNVERIFIED，不恒真。"""
    if not text or not text.strip():
        return {"status": "UNVERIFIED", "detail": "no_log_collected"}
    if LOG_FAILURE_MARKER in text:
        return {"status": "FAIL", "detail": "log_has_failure_marker"}
    if not re.search(r"tofd", text):
        return {"status": "PRECONDITION_FAIL", "detail": "no_tofd_line"}
    return {"status": "PASS", "detail": "tofd_log_clean"}


def judge_service(text):
    """必须真的抓到 active (running) 行；空文本 UNVERIFIED。"""
    if not text or not text.strip():
        return {"status": "UNVERIFIED", "detail": "no_status_collected"}
    if SERVICE_RUNNING_RE.search(text):
        return {"status": "PASS", "detail": "active_running"}
    return {"status": "FAIL", "detail": "not_active_running"}


def judge_voltage(v):
    """供电量测；未量到 UNVERIFIED（不猜 3.3 还是 5）。"""
    if v is None or v == "":
        return {"status": "UNVERIFIED", "detail": "voltage_not_measured"}
    try:
        value = float(v)
    except (TypeError, ValueError):
        return {"status": "UNVERIFIED", "detail": "voltage_unparseable"}
    if VIN_MIN_V <= value <= VIN_MAX_V:
        return {"status": "PASS", "detail": "within_range"}
    return {"status": "FAIL", "detail": "out_of_range:%s" % value}


def judge_all(evidence):
    """汇总判据。FAIL > PRECONDITION_FAIL > UNVERIFIED > PASS。"""
    checks = {
        "scan": judge_scan(parse_scan_output(evidence.get("scan_text"))),
        "tofd_log": judge_tofd_log(evidence.get("tofd_log")),
        "service": judge_service(evidence.get("service_status")),
        "voltage": judge_voltage(evidence.get("vin_volts")),
    }
    statuses = [c["status"] for c in checks.values()]
    if "FAIL" in statuses:
        verdict = "FAIL"
    elif "PRECONDITION_FAIL" in statuses:
        verdict = "PRECONDITION_FAIL"
    elif "UNVERIFIED" in statuses:
        verdict = "UNVERIFIED"
    else:
        verdict = "PASS"
    return {"verdict": verdict, "checks": checks}


# ---- CLI 自检：负对照列表为模块级单一权威，计数不写死 ----
def _good_evidence():
    return {
        "scan_text": "%s -> [0x18,0x6A,%s]" % (TOF_BUS, TOF_ADDR),
        "tofd_log": "tofd[123]: ranging at 15Hz, ok",
        "service_status": "Active: active (running)",
        "vin_volts": 3.3,
    }


def _mut(fields):
    def apply(base):
        out = dict(base)
        out.update(fields)
        return out
    return apply


TRIALS = (
    ("tof_absent", _mut({"scan_text": "i2c-3 -> [0x18,0x6A]"}), "FAIL"),
    ("positive_0x6A_missing", _mut({"scan_text": "i2c-3 -> [0x18,0x52]"}), "PRECONDITION_FAIL"),
    ("positive_0x18_missing", _mut({"scan_text": "i2c-3 -> [0x6A,0x52]"}), "PRECONDITION_FAIL"),
    ("empty_scan", _mut({"scan_text": ""}), "PRECONDITION_FAIL"),
    ("wrong_bus", _mut({"scan_text": "i2c-6 -> [0x18,0x6A,0x52]"}), "PRECONDITION_FAIL"),
    ("log_failure_marker", _mut({"tofd_log": "tofd: " + LOG_FAILURE_MARKER}), "FAIL"),
    ("empty_log", _mut({"tofd_log": ""}), "UNVERIFIED"),
    ("no_tofd_in_log", _mut({"tofd_log": "unrelated daemon started"}), "PRECONDITION_FAIL"),
    ("service_inactive", _mut({"service_status": "Active: inactive (dead)"}), "FAIL"),
    ("empty_service", _mut({"service_status": ""}), "UNVERIFIED"),
    ("voltage_low", _mut({"vin_volts": 2.5}), "FAIL"),
    ("voltage_missing", _mut({"vin_volts": None}), "UNVERIFIED"),
)


def selftest():
    failures = []
    total = 0

    good = _good_evidence()
    total += 1
    verdict = judge_all(good)["verdict"]
    if verdict != "PASS":
        failures.append("good_case expected PASS got %s" % verdict)

    for name, mutate, expected in TRIALS:
        total += 1
        got = judge_all(mutate(good))["verdict"]
        if got != expected:
            failures.append("%s expected %s got %s" % (name, expected, got))

    # 元负对照：把 judge_scan 换成恒 PASS，缺 0x52 的 trial 必须被放行 => 证明测试确实敏感
    total += 1
    original = globals()["judge_scan"]
    try:
        globals()["judge_scan"] = lambda parsed: {"status": "PASS", "detail": "tampered"}
        tampered = judge_all(_mut({"scan_text": "i2c-3 -> [0x18,0x6A]"})(good))["verdict"]
        if tampered != "PASS":
            failures.append("meta_negative_control: tampered judge_scan should let tof_absent pass")
    finally:
        globals()["judge_scan"] = original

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
    # 无参：从 stdin 读 JSON evidence，输出判据 JSON（CLI 真跑路径）
    import json
    try:
        evidence = json.load(sys.stdin)
    except Exception as exc:
        print(json.dumps({"verdict": "UNVERIFIED", "error": "bad_json:%s" % exc}))
        sys.exit(2)
    print(json.dumps(judge_all(evidence), ensure_ascii=False, indent=2))
