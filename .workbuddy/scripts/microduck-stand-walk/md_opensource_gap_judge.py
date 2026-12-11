#!/usr/bin/env python3
"""
开源对照审计（取长补短）：EasyDuck / ROS2 teleop_twist_joy / Acc-CBF-QP
对照 control48 板级实现与板证，分层判定差距。纯离线，零板写。

一手来源（本次 WebFetch 2026-12-05，URL 记入证据 provenance）：
  E1 EasyDuck docs/zh-CN/low-battery.md：
       config/board/robotd.toml [safety] low_battery_sit=true,
       low_battery_voltage=6.2, battery_empty_shutdown=false；
       触发：非0平滑电压<=6.2（~10s EMA，~1Hz）；坐下>=2s + 腿速<0.15rad/s
       + 角误差<0.15rad 持续0.5s 后断力；6s 超时断力不声称坐下成功；
       恢复：断力确认后电压>6.6V 持续3s 才解锁；不自动上力；不关机。
  E2 EasyDuck connection-setup.md：
       PS5 PS+Create → scan → pair/trust/connect 并核对；
       easyduck-gamepad-reconnect.timer 开机重试自动重连；手动断开暂停本次开机重连。
  E3 EasyDuck imu-drivers.md：
       LSM6DSV16X(0x6B/0x6A)+BNO085(0x4B/0x4A)；model 关联标定；
       150ms 新鲜度；>30min 连续采样验收。
  E4 ROS2 teleop_twist_joy rolling config/ps5.config.yaml：
       enable_button=7(L2), enable_turbo_button=5(L1), require_enable_button=true(默认)
       —— deadman 是「按住才动」，与 padd 的「Select 释放才停」互补。
  E5 Acc-CBF-QP arXiv 2607.14488：
       RL 等效力矩→加速度空间 QP 投影→关节位置/速度/力矩/自碰撞 CBF；
       H1 硬件 400Hz 下 0.348ms；违规 10.04/s→0.80/s（-92%）；
       限制：QP 可行性前提、完美加速度跟踪假设、有界扰动只保证邻域。

对照结论分四类（不可混同）：
  SAME      已有一致（不重复造）
  DISABLED  源码有但板级关闭（启用需用户拍板 + 真机验收）
  MISSING   确实缺（需新增，属产品决策）
  N/A       不适用/源码代不同（不可照搬）

判据：
  低电量：control48 有 BATTERY_EMPTY_V=6.6 + battery_empty_shutdown + EMA~10s +
          坐下断力序列；板级 safety 段 battery_empty_shutdown=false ⇒ DISABLED。
          EasyDuck 的 6.2V 触发 + 6.6V/3s 恢复滞回、low_battery_sit 是 EU 独有增强 ⇒ MISSING。
  手柄重连：板证无 gamepad reconnect timer ⇒ MISSING（但需 BLE 配对物理前提）。
  IMU 型号：板上 bus IMU 已闭环(B19) + 无 0x6B(B6 硬件缺) ⇒ N/A（型号扩展属硬件）。
  deadman：padd=Select 释放停+turbo 无；ROS2=按住才动 ⇒ SAME(语义不同，均已 deadman)。
  CBF-QP：control48 有 target_raw clamp + validate + 唯一写句柄，无加速度级 QP/CBF ⇒
          ENHANCEMENT（结构保证 substitute，属高阶增强，当前物理门未开不适用）。

用法：
  python md_opensource_gap_judge.py --probe <opensource-gap-probe.json> \
      --model-rs <model.rs> --main-rs <main.rs> --deploy-toml <deploy/robotd.toml> \
      --out <out.json> [--selftest]
"""
import argparse
import json
import re
import sys

PROVENANCE = {
    "EasyDuck-low-battery": "https://github.com/jlckfb/easyduck/blob/main/docs/zh-CN/low-battery.md",
    "EasyDuck-connection": "https://github.com/jlckfb/easyduck/blob/main/docs/zh-CN/connection-setup.md",
    "EasyDuck-imu": "https://github.com/jlckfb/easyduck/blob/main/docs/zh-CN/imu-drivers.md",
    "ROS2-teleop-ps5": "https://raw.githubusercontent.com/ros2/teleop_twist_joy/rolling/config/ps5.config.yaml",
    "ACC-CBF-QP": "https://arxiv.org/abs/2607.14488",
    "fetched": "2026-12-05",
}

# ── selftest 最小一手文本 ──────────────────────────────────────────────────
_MODEL = 'pub const BATTERY_EMPTY_V: f64 = 6.6;\npub fn battery_percent(volts: f64) -> f64 {\n ((volts - BATTERY_EMPTY_V)/(BATTERY_FULL_V-BATTERY_EMPTY_V)).clamp(0.0,1.0)*100.0\n}\n'
_MAIN = '''const HOME_RAMP: Duration = Duration::from_secs(2);
const BATTERY_EMA_TAU: f64 = 10.0;
let battery_empty = params.safety.battery_empty_shutdown
    && battery_v > 0.0 && battery_v <= duck_control::model::BATTERY_EMPTY_V;
if !powered_off && shutdown_sit.is_none() && (intents.take_shutdown() || battery_empty) {
   // sit then power off
}
'''
_TOML = '# [safety]\n# battery_empty_shutdown = true\n# voltage_adapt = true\n'


def _find(o, k):
    if isinstance(o, dict):
        if k in o:
            return o[k]
        for v in o.values():
            r = _find(v, k)
            if r is not None:
                return r
    return None


def audit(probe, model_rs, main_rs, deploy_toml):
    ck = []
    add = lambda n, ok, d="": ck.append({
        "name": n, "status": "PASS" if ok else "FAIL", "detail": str(d)[:240]})

    # A 一手源码不变量
    add("src_battery_empty_const", bool(re.search(r"BATTERY_EMPTY_V:\s*f64\s*=\s*6\.6", model_rs)),
        "model.rs BATTERY_EMPTY_V=6.6")
    add("src_battery_shutdown_gate",
        "battery_empty_shutdown" in main_rs and "BATTERY_EMPTY_V" in main_rs,
        "main.rs battery_empty = shutdown_flag && v>0 && v<=EMPTY")
    add("src_sit_then_off", bool(re.search(r"shutdown_sit\.is_none\(\)", main_rs)),
        "main.rs sit-then-power-off sequence")
    add("src_ema_smoothing", bool(re.search(r"EMA|ema|~10\s*s|10\.0", main_rs)),
        "main.rs ~10s EMA")
    add("deploy_defaults_documented", "battery_empty_shutdown" in deploy_toml,
        "deploy/robotd.toml documents battery_empty_shutdown")

    # B 板证现状（读取失败不冒充关闭）
    rd = _find(probe, "robotd_toml_read") or {}
    safety = _find(probe, "safety_section")
    bkeys = _find(probe, "battery_keys") or {}
    add("board_toml_read_ok", rd.get("rc") == 0 and rd.get("bytes", 0) > 100,
        "rc=%s bytes=%s" % (rd.get("rc"), rd.get("bytes")))
    add("board_safety_parsed", isinstance(safety, str) and len(safety) > 5,
        "safety=%s" % (safety[:60] if safety else None))
    bat_off = str(bkeys.get("battery_empty_shutdown", "")).strip().lower() == "false"
    add("board_battery_shutdown_off", bat_off,
        "battery_empty_shutdown=%s" % bkeys.get("battery_empty_shutdown"))

    # C 开源对照分层
    gpad = _find(probe, "gamepad_timers") or {}
    gpad_out = gpad.get("out", "") if isinstance(gpad, dict) else ""
    has_reconnect = bool(re.search(r"reconnect", gpad_out, re.I))
    health = _find(probe, "health") or {}
    hout = health.get("out", "") if isinstance(health, dict) else ""
    unhealthy = '"healthy":false' in hout.replace(" ", "")
    bus_dead = "missing IDs [10, 11, 12, 13, 14, 20, 21, 22, 23, 24, 30, 31, 32, 33, 34]" in hout
    # 一致性守卫：不健康标志与 15 ID 全缺失必须同真同假，否则读数自相矛盾
    add("board_health_consistent", unhealthy == bus_dead,
        "unhealthy=%s bus_all_missing=%s" % (unhealthy, bus_dead))

    gaps = [
        {"topic": "低电量坐下断力-核心", "class": "SAME",
         "detail": "control48 有 BATTERY_EMPTY_V=6.6 + EMA + 坐下断力；与 EasyDuck 同源同机制"},
        {"topic": "低电量坐下断力-板级启用", "class": "DISABLED" if bat_off else "UNKNOWN",
         "detail": "板上 [safety] battery_empty_shutdown=false（EasyDuck 泰山派板级显式 true）"},
        {"topic": "低电量 6.2V 早触发+6.6V/3s 恢复滞回", "class": "MISSING",
         "detail": "EasyDuck low_battery_sit/voltage 与恢复计时为独有增强；control48 只有单一 6.6V empty"},
        {"topic": "PS5 开机自动重连 timer", "class": "MISSING" if not has_reconnect else "SAME",
         "detail": "板上无 gamepad reconnect timer（EasyDuck 有 easyduck-gamepad-reconnect.timer）"},
        {"topic": "IMU 多型号(LSM6DSV16X/BNO085)", "class": "N/A",
         "detail": "板上 bus IMU 已闭环(B19)、无 0x6B(B6 硬件缺)；型号扩展属硬件不属代码差距"},
        {"topic": "deadman 按住才动", "class": "SAME",
         "detail": "ROS2 teleop require_enable_button=true 与 padd Select-release-stop 语义不同但均有 deadman"},
        {"topic": "加速度级 CBF-QP 安全滤波", "class": "ENHANCEMENT",
         "detail": "control48 有 target_raw clamp+validate+唯一写句柄，无 CBF-QP；物理门未开时不适用"},
    ]
    add("gap_taxonomy_complete", len(gaps) >= 6 and
        {g["class"] for g in gaps} >= {"SAME", "DISABLED", "MISSING", "N/A", "ENHANCEMENT"},
        "classes=%s" % sorted({g["class"] for g in gaps}))

    verdict = ("OPENSOURCE_GAP_AUDIT_OK" if all(x["status"] == "PASS" for x in ck)
               else "OPENSOURCE_GAP_AUDIT_FAIL")
    return {
        "verdict": verdict,
        "n_pass": sum(x["status"] == "PASS" for x in ck),
        "n_fail": sum(x["status"] == "FAIL" for x in ck),
        "checks": ck, "gaps": gaps, "provenance": PROVENANCE,
        "board_state": {
            "unhealthy": unhealthy, "bus_all_15_missing": bus_dead,
            "gamepad_reconnect_timer": has_reconnect,
            "battery_empty_shutdown": bkeys.get("battery_empty_shutdown"),
        },
        "boundary": ("OFFLINE_SOURCE_COMPARISON; no board write; no intent; "
                     "DISABLED means source-present-board-off, not absent; "
                     "MISSING needs product decision + physical validation; "
                     "bus currently fully down => no physical action; "
                     "ship_verdict=NOT_SHIPPABLE"),
    }


def _good_probe():
    return {
        "robotd_toml_read": {"rc": 0, "bytes": 2193},
        "safety_section": '"limp_fall" = false\n"battery_empty_shutdown" = false',
        "battery_keys": {"battery_empty_shutdown": "false", "action_scale": "0.7"},
        "gamepad_timers": {"out": "padd.service loaded failed failed Robot gamepad intent client",
                           "rc": 0},
        "health": {"out": '{"result":{"healthy":false,"reason":"motor bus startup: ... missing IDs [10, 11, 12, 13, 14, 20, 21, 22, 23, 24, 30, 31, 32, 33, 34]..."}}'},
    }


def selftest():
    print("== selftest ==")
    tests = []

    def t(name, probe, model, main, toml, expect):
        r = audit(probe, model, main, toml)
        ok = r["verdict"] == expect
        tests.append(ok)
        print("  %-26s %s (%s)" % (name, "PASS" if ok else "FAIL", r["verdict"]))

    t("baseline", _good_probe(), _MODEL, _MAIN, _TOML, "OPENSOURCE_GAP_AUDIT_OK")
    # 负对照1：删 BATTERY_EMPTY_V 常量
    t("neg_no_battery_const", _good_probe(), _MODEL.replace("BATTERY_EMPTY_V: f64 = 6.6", "X: f64 = 6.6"),
      _MAIN, _TOML, "OPENSOURCE_GAP_AUDIT_FAIL")
    # 负对照2：删 shutdown 门
    t("neg_no_shutdown_gate", _good_probe(), _MODEL,
      _MAIN.replace("battery_empty_shutdown", "x_shutdown"), _TOML, "OPENSOURCE_GAP_AUDIT_FAIL")
    # 负对照3：板 toml 读取失败
    bad = _good_probe()
    bad["robotd_toml_read"] = {"rc": 1, "bytes": 0}
    t("neg_toml_unreadable", bad, _MODEL, _MAIN, _TOML, "OPENSOURCE_GAP_AUDIT_FAIL")
    # 负对照4：safety 段解析失败
    bad = _good_probe(); bad["safety_section"] = None
    t("neg_safety_unparsed", bad, _MODEL, _MAIN, _TOML, "OPENSOURCE_GAP_AUDIT_FAIL")
    print("SELFTEST %d/%d %s" % (sum(tests), len(tests),
                                 "ALL_PASS" if all(tests) else "HAS_FAIL"))
    return 0 if all(tests) else 3


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--probe")
    ap.add_argument("--model-rs")
    ap.add_argument("--main-rs")
    ap.add_argument("--deploy-toml")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if not all((a.probe, a.model_rs, a.main_rs, a.deploy_toml)):
        ap.error("需要 --probe --model-rs --main-rs --deploy-toml")
    r = audit(json.load(open(a.probe, encoding="utf-8")),
              open(a.model_rs, encoding="utf-8").read(),
              open(a.main_rs, encoding="utf-8").read(),
              open(a.deploy_toml, encoding="utf-8").read())
    txt = json.dumps(r, ensure_ascii=False, indent=2)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(txt + "\n")
    print("VERDICT", r["verdict"], "PASS", r["n_pass"], "FAIL", r["n_fail"])
    print("board_state", json.dumps(r["board_state"], ensure_ascii=False))
    print("classes", sorted({g["class"] for g in r["gaps"]}))
    return 0 if r["verdict"] == "OPENSOURCE_GAP_AUDIT_OK" else 3


if __name__ == "__main__":
    sys.exit(main())
