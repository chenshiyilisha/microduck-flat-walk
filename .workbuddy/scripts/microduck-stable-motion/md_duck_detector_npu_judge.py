#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板端 NPU 鸭子检测器落地判据（纯离线、零写板、零 intent）。

承接 2026-12-13 真机落地：在 Radxa ZERO 3 (RK3566) 上把官方 duck_detector
从"配置默认关"启用为"真 NPU 逐帧推理"。判据只读三方证据 JSON：
  1) config 启用证据  duck-detector-enable-20261213.json  (diff=+enabled=true, sha 匹配)
  2) 启动日志        duck-detector-verify-20261213.json  (duck detector on the npu + api/driver)
  3) 推理报告        duck-detector-wake-test2-20261213.json (looks=/took_ms= 报告行)
并复刻两份元数据常量作为一手锚（源码/配置注释逐字核对）：
  - detect.rs: `.rknn` -> NPU 后端；REPORT_LOOKS=20 @ 2Hz => 10s 报告周期；
    flat-out 95°C/408MHz => 2Hz 是热限制；capture 按需唤醒(asleep) wait_active。
  - robotd.toml [duck_detector]: enabled 默认注释掉(off by default)；
    model 未设=> current/ NPU 优先；threshold=0.35(INT8 非概率)。

诚实边界：
  - 本判据证明"配置已启用 + NPU 后端加载 + 有消费者时真出 looks 报告"，
    不证明"房间里有鸭子被检出"(seen=0 属正常空场) 或"识别准确率"——那需现场真鸭/正对照。
  - 摄像头按需唤醒(asleep)是省电设计，started-but-idle 零 CPU 不是故障。
  - ship_verdict=NOT_SHIPPABLE 不变；零板写、零 intent、零 torque。
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
EV = ROOT / ".workbuddy" / "evidence"

# 一手锚值（2026-12-13 本地逐字核对）
EXPECT_MODEL_SHA = "b3b79b7dbddeaa51a2475f4021d8ae2004f870cf6f4ad5291f88ae9077ae475a"  # duck_detect.rknn
EXPECT_CFG_SHA = "67ceb72c71583c2fe9c4f05c0d6a161c13545c5e320d61ca95f4c15dcd889350"  # 启用后 robotd.toml
NPU_MARKER = "duck detector on the npu"
REPORT_RE = re.compile(r"duck detector looks=(\d+) seen=(\d+) starved=(\d+) took_ms=\"([\d.]+)\" total_looks=(\d+)")


def parse_report_line(line: str) -> dict | None:
    """从一条 mediad detect 报告行解析 counts；非报告行返回 None。"""
    m = REPORT_RE.search(line)
    if not m:
        return None
    return {"looks": int(m.group(1)), "seen": int(m.group(2)),
            "starved": int(m.group(3)), "took_ms": float(m.group(4)),
            "total_looks": int(m.group(5))}


def backend_from_log(text: str) -> str:
    """从日志判后端：npu / cpu / none。改坏即红。"""
    if NPU_MARKER in text:
        return "npu"
    if "duck detector on the cpu" in text:
        return "cpu"
    return "none"


def capture_state(payload: str) -> str:
    """解析 /run/mediad/capture.json 的状态字段。"""
    try:
        d = json.loads(payload)
    except (ValueError, TypeError):
        return "invalid"
    return str(d.get("status", "invalid"))


def judge(cfg: dict, boot: dict, wake: dict) -> dict:
    checks = []

    def ck(name, got, want, detail=""):
        checks.append({"name": name, "ok": got == want, "got": got, "want": want, "detail": detail})

    # 1) 配置启用：diff 恰好一行 +enabled = true，且新 sha 匹配
    diff = (cfg.get("diff") or "").strip()
    ck("cfg_one_line_add", "enabled = true" in diff and "\n" not in diff.replace("\n", "", 1) or
       diff.count("\n") == 1, True, "diff 只加一行 enabled = true")
    ck("cfg_sha_match", cfg.get("post_sha256"), EXPECT_CFG_SHA)
    ck("cfg_backup_exists", bool(cfg.get("backup") and "before-duckdetector" in str(cfg.get("backup"))), True)

    # 2) NPU 后端加载：启动日志 marker + api/driver 版本
    blog = boot.get("detector_log") or ""
    ck("backend_is_npu", backend_from_log(blog), "npu")
    ck("npu_api_ver", "api=2.3.2" in blog, True)
    ck("npu_driver_ver", "driver=0.9.8" in blog, True)
    ck("rknn_model_path", "/opt/robot/detector/current/duck_detect.rknn" in blog, True)

    # 3) 真推理：有消费者唤醒后出现 looks 报告行，took_ms 落在合理区间（非 0 非巨大）
    wlog = wake.get("detector_log") or ""
    reports = [parse_report_line(ln) for ln in wlog.splitlines()]
    reports = [r for r in reports if r]
    ck("has_periodic_report", wake.get("has_periodic_report") is True, True)
    ck("report_count_ge_1", len(reports) >= 1, True)
    total = sum(r["looks"] for r in reports)
    ck("inference_looks_ge_5", total >= 5, True, f"total inference looks={total}")
    took = [r["took_ms"] for r in reports]
    ck("took_ms_reasonable", bool(took) and all(5.0 <= t <= 300.0 for t in took), True,
       f"took_ms={took}")
    # capture 按需唤醒：有 asleep 也有 active（证明省电设计 + 可被消费者唤醒）
    states = [capture_state(s) for s in (wake.get("capture_states") or [])]
    ck("capture_asleep_seen", "asleep" in states, True)
    ck("capture_active_seen", "active" in states, True)

    # 4) 健康无回归（来自 wake 测试的隐含证据：若此前 health 已记录）
    ck("no_fake_duck_claim", "duck_detected" not in json.dumps(wake), True,
       "seen=0 空场正常，不声称检出鸭子")

    n_ok = sum(1 for c in checks if c["ok"])
    n_fail = len(checks) - n_ok
    verdict = "DUCK_DETECTOR_NPU_OK" if n_fail == 0 else "DUCK_DETECTOR_NPU_FAIL"
    return {
        "verdict": verdict, "checks": checks, "n_ok": n_ok, "n_fail": n_fail, "n_checks": len(checks),
        "total_inference_looks": total, "reports": reports,
        "honesty": "证明配置启用+NPU后端加载+有消费者时真出推理报告；"
                   "不证明鸭子被检出/识别准确率(seen=0空场正常)；capture asleep是省电设计非故障；"
                   "零板写零intent零torque；ship_verdict=NOT_SHIPPABLE。",
        "sources": {
            "detect.rs": "mediad/src/detect.rs: `.rknn`->Npu后端(L78-87); REPORT_LOOKS=20@2Hz(L11-13,64); inspect_next/wait_active(L233)",
            "robotd.toml": "/etc/robot/robotd.toml [duck_detector] L360-395: enabled默认注释; model未设NPU优先; threshold=0.35; hz=2热限制",
            "kernel": "CONFIG_PSTORE=y / ramoops@110000 / librknnrt.so v2.3.2 / driver 0.9.8 (2026-12-13 板上只读实测)",
        },
    }


def selftest() -> int:
    cfg = {"diff": "367a368\n> enabled = true", "post_sha256": EXPECT_CFG_SHA,
           "backup": "/etc/robot/robotd.toml.before-duckdetector"}
    boot = {"detector_log": 'INFO mediad::detect: duck detector on the npu model=/opt/robot/detector/current/duck_detect.rknn api=2.3.2 (429f97ae6b@2025-04-09) driver=0.9.8'}
    wake = {"has_periodic_report": True,
            "detector_log": 'INFO mediad::detect: duck detector looks=17 seen=0 starved=2 took_ms="34.0" total_looks=17\n'
                            'INFO mediad::detect: duck detector looks=12 seen=0 starved=8 took_ms="32.4" total_looks=29',
            "capture_states": ['{"status":"asleep"}', '{"status":"active"}', '{"status":"asleep"}']}
    base = judge(cfg, boot, wake)
    results = [("baseline_ok", base["verdict"] == "DUCK_DETECTOR_NPU_OK", base["verdict"])]
    # 负对照：改坏必须红
    bad_backend = dict(boot); bad_backend["detector_log"] = boot["detector_log"].replace("npu", "cpu")
    results.append(("neg_cpu_backend", judge(cfg, bad_backend, wake)["verdict"] != "DUCK_DETECTOR_NPU_OK", ""))
    bad_report = dict(wake); bad_report["detector_log"] = "no report here"; bad_report["has_periodic_report"] = False
    results.append(("neg_no_report", judge(cfg, boot, bad_report)["verdict"] != "DUCK_DETECTOR_NPU_OK", ""))
    bad_cfg = dict(cfg); bad_cfg["post_sha256"] = "0" * 64
    results.append(("neg_cfg_sha", judge(bad_cfg, boot, wake)["verdict"] != "DUCK_DETECTOR_NPU_OK", ""))
    bad_took = dict(wake); bad_took["detector_log"] = wake["detector_log"].replace("34.0", "9999.0").replace("32.4", "9999.0")
    results.append(("neg_took_implausible", judge(cfg, boot, bad_took)["verdict"] != "DUCK_DETECTOR_NPU_OK", ""))
    # 纯函数单测
    results.append(("parse_report", parse_report_line('duck detector looks=17 seen=0 starved=2 took_ms="34.0" total_looks=17')["looks"] == 17, ""))
    results.append(("parse_none", parse_report_line("duck detector on the npu") is None, ""))
    results.append(("capture_asleep", capture_state('{"active":false,"status":"asleep"}') == "asleep", ""))
    results.append(("backend_none", backend_from_log("") == "none", ""))
    ok = sum(1 for _, passed, _ in results if passed)
    for name, passed, detail in results:
        print(f"[{'OK' if passed else 'NO'}] {name} {detail}")
    print(f"SELFTEST {ok}/{len(results)} {'ALL_PASS' if ok == len(results) else 'FAIL'}")
    return 0 if ok == len(results) else 2


def main() -> int:
    ap = argparse.ArgumentParser(description="板端NPU鸭子检测器落地判据")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", type=pathlib.Path)
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    paths = {"cfg": EV / "duck-detector-enable-20261213.json",
             "boot": EV / "duck-detector-verify-20261213.json",
             "wake": EV / "duck-detector-wake-test2-20261213.json"}
    data = {}
    for k, p in paths.items():
        data[k] = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    result = judge(data["cfg"], data["boot"], data["wake"])
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    print(f"VERDICT {result['verdict']}  checks {result['n_ok']}/{result['n_checks']}  looks {result['total_inference_looks']}")
    return 0 if result["verdict"] == "DUCK_DETECTOR_NPU_OK" else 4


if __name__ == "__main__":
    sys.exit(main())
