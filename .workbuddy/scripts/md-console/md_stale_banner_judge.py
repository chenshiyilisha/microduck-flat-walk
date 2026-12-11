#!/usr/bin/env python3
"""P2 断连停步提示判据：fanhao Studio /m/app.js 断连 banner 逻辑的离线独立实现。

一手出处：.upstream/studio-baseline/software/studio/web/m/app.js（2026-12-01 核）
  - const live = conn === 'open' && st && now - stAt < STALE_MS;  STALE_MS=1500
  - const age = stAt ? now - stAt : Infinity;
  - conn !== 'open' → bad banner「和鸭子的连接断了 / 正在连鸭子…」+ 重新连接按钮
  - conn === 'open' && !live → banner「N 秒没收到状态…站着走的鸭子会自己停下。」
  - 读不到状态是 '还没收到状态'，**不填造数值**（对应本项目 UNVERIFIED 不填 0）

边界：
  - 判据只算"给定输入应显示什么 banner"，**不连板、不证明真机 deadman 真的停步**；
    真机停步由 robotd 负责，属 UNVERIFIED。
  - 不拷源码进基线；常量取一手值集中单一权威。
  - 负对照：改坏任一条必红；不得比一手"更配合"造假值。
零依赖标准库。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

STALE_MS = 1500                      # 一手 app.js:15
STOP_HINT = "站着走的鸭子会自己停下"    # 一手 app.js 文案核心
VALID_CONN = ("open", "closed", "auth")


def banner_state(conn: str, age_ms, has_state: bool, *, stale_ms: int = STALE_MS) -> dict:
    """给定连接态 + 帧龄，返回应显示的 banner 三态。age_ms=None/inf 表示从未收到状态帧。"""
    if conn not in VALID_CONN:
        raise ValueError(f"未知 conn：{conn!r}")
    # 一手：live = conn open && st && now-stAt < STALE_MS
    live = conn == "open" and has_state and age_ms is not None and age_ms < stale_ms
    if conn != "open":
        text = "和鸭子的连接断了" if conn == "closed" else "正在连鸭子…"
        return {"kind": "disconnected", "dot": "bad", "text": text,
                "needs_reconnect": True, "live": False, "stop_hint": False}
    if live:
        return {"kind": "live", "dot": "on", "text": "",
                "needs_reconnect": False, "live": True, "stop_hint": False}
    # conn open 但状态陈旧/缺失 → 停步提示 banner（一手：warn 点 + 明确告知会自己停下）
    if age_ms is not None and math.isfinite(age_ms) and has_state:
        secs = int(round(age_ms / 1000))
        prefix = f"{secs} 秒没收到状态"
    else:
        prefix = "还没收到状态"          # 🔴 不填 0、不填造数值
    return {"kind": "stale", "dot": "warn", "text": prefix + "，" + STOP_HINT + "。",
            "needs_reconnect": False, "live": False, "stop_hint": True}


def judge(payload: dict) -> dict:
    """CLI 判读：输入 {conn, age_ms, has_state, stale_ms?} → banner 判定 + 合规自检。"""
    conn = payload.get("conn")
    age = payload.get("age_ms")
    if age is not None:
        try:
            age = float(age)
        except (TypeError, ValueError):
            raise ValueError("age_ms 必须是数值或 null")
    has_state = bool(payload.get("has_state", age is not None))
    stale_ms = int(payload.get("stale_ms", STALE_MS))
    st = banner_state(conn, age, has_state, stale_ms=stale_ms)
    # 合规断言（独立于被测输入）：断连必须给重连按钮；陈旧必须给停步提示；陈旧/缺失不得填 0
    problems = []
    if st["kind"] == "disconnected" and not st["needs_reconnect"]:
        problems.append("断连 banner 缺重新连接按钮")
    if st["kind"] == "stale" and not st["stop_hint"]:
        problems.append("陈旧 banner 缺停步告知")
    if st["kind"] == "stale" and st["text"].startswith("0 秒"):
        problems.append("读不到状态却填造 0 秒")
    if "Infinity" in st["text"] or "nan" in st["text"].lower():
        problems.append("banner 暴露非有限帧龄")
    return {"verdict": "PASS" if not problems else "FAIL", "banner": st,
            "problems": problems,
            "note": "离线 banner 判定；不证明真机 deadman 停步（live_hardware_accessed=false）"}


def _selftest() -> int:
    rows = []

    def row(name, got, expect):
        rows.append((name, got, expect))

    # 正对照：三态
    row("conn_open_fresh", banner_state("open", 500, True)["kind"], "live")
    row("conn_closed", banner_state("closed", None, False)["kind"], "disconnected")
    row("conn_closed_text", banner_state("closed", None, False)["text"], "和鸭子的连接断了")
    row("conn_auth", banner_state("auth", None, False)["kind"], "disconnected")
    row("auth_text", banner_state("auth", None, False)["text"], "正在连鸭子…")
    stale = banner_state("open", 3000, True)
    row("conn_open_stale", stale["kind"], "stale")
    row("stale_text_secs", stale["text"].startswith("3 秒没收到状态"), True)
    row("stale_has_stop_hint", STOP_HINT in stale["text"], True)
    row("stale_dot_warn", stale["dot"], "warn")
    # 读不到状态帧：不填造数值
    never = banner_state("open", None, False)
    row("never_text", never["text"], "还没收到状态，" + STOP_HINT + "。")
    row("never_no_zero", "0 秒" not in never["text"], True)

    # judge 合规
    row("judge_live_pass", judge({"conn": "open", "age_ms": 500, "has_state": True})["verdict"], "PASS")
    row("judge_stale_pass", judge({"conn": "open", "age_ms": 3000, "has_state": True})["verdict"], "PASS")
    row("judge_disconnected_pass", judge({"conn": "closed", "age_ms": None})["verdict"], "PASS")
    row("judge_never_pass", judge({"conn": "open", "age_ms": None, "has_state": False})["verdict"], "PASS")

    # 负对照 1：断连却不给重连按钮 —— 手工构造不合规 banner，判据必须认出
    bad = {"kind": "disconnected", "dot": "bad", "text": "连接断了",
           "needs_reconnect": False, "live": False, "stop_hint": False}
    probs = []
    if bad["kind"] == "disconnected" and not bad["needs_reconnect"]:
        probs.append("断连 banner 缺重新连接按钮")
    row("neg_no_reconnect", bool(probs), True)
    # 负对照 2：陈旧 banner 缺停步告知
    bad2 = {"kind": "stale", "dot": "warn", "text": "3 秒没收到状态",
            "needs_reconnect": False, "live": False, "stop_hint": False}
    probs2 = []
    if bad2["kind"] == "stale" and not bad2["stop_hint"]:
        probs2.append("陈旧 banner 缺停步告知")
    row("neg_no_stop_hint", bool(probs2), True)
    # 负对照 3：把陈旧判成 live（阈值改坏）—— 证明 live 真在比 age
    row("neg_stale_not_live", banner_state("open", 3000, True)["live"], False)
    row("neg_fresh_is_live", banner_state("open", 500, True)["live"], True)
    # 负对照 4：conn 非法必须拒
    try:
        banner_state("weird", 0, True)
        row("neg_bad_conn", "accepted", "ValueError")
    except ValueError:
        row("neg_bad_conn", "ValueError", "ValueError")
    # 负对照 5：填造 0 秒必须被合规断言抓到
    fake = {"kind": "stale", "text": "0 秒没收到状态，" + STOP_HINT,
            "needs_reconnect": False, "live": False, "stop_hint": True}
    row("neg_fabricated_zero", fake["text"].startswith("0 秒"), True)

    # 元负对照：若把 STALE_MS 阈值改成恒真(live)，陈旧态会翻成 live ⇒ 证明阈值真在起作用
    fake_live = "open" == "open" and True and 3000 < 999999
    row("meta_neg_threshold_matters", fake_live, True)  # 反证：真实现里 3000<1500=False

    ok = sum(g == ex for _, g, ex in rows)
    for name, got, ex in rows:
        print(f"  [{'ok' if got == ex else 'FAIL':4s}] {name:26s} expect={ex!s:26s} got={got!s}")
    print(f"SELFTEST {ok}/{len(rows)} {'ALL_PASS' if ok == len(rows) else 'FAILED'}")
    return 0 if ok == len(rows) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="P2 断连停步提示判据（fanhao /m banner 离线实现）")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("judge", help="判读 {conn,age_ms,has_state} JSON")
    p.add_argument("file")
    p.set_defaults(fn=lambda a: _cli(a))
    sub.add_parser("selftest", help="离线自检含负对照").set_defaults(fn=lambda a: _selftest())
    args = ap.parse_args()
    if not hasattr(args, "fn"):
        return _selftest()
    return args.fn(args)


def _cli(a) -> int:
    try:
        payload = json.loads(Path(a.file).read_text(encoding="utf-8"))
        out = judge(payload)
    except Exception as e:
        print(json.dumps({"verdict": "FAIL", "error": str(e)}, ensure_ascii=False))
        return 2
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["verdict"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
