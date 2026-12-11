#!/usr/bin/env python3
"""未验证项三态机：去做(todo) / 已完成(done) / 跳过(skip)。

借鉴一手：fanhao375/microduck-replica 的 Studio README「上手清单」——
「每一行任何时候都有三个按钮：去做 / 已完成 / 跳过」「标记绑这一步的指纹
（舵机零位、IMU 方向、标定、手柄……），指纹变了就不算、回到该做」。
本项目把「指纹」实现为**证据文件内容的 sha256**：标记 done 必须落至少一个
证据文件；之后证据缺失/改动 ⇒ check 自动回退 todo。

单一权威：
  - 项目/优先级/下一步：docs/active/microduck-未验证项清单与下一步-2026-12-01.md（源码表）
  - 三态与指纹：本目录 unverified_state.json（init 从 md 生成，不手写第二份清单）

铁律：UNVERIFIED != PASS、COLLECTED != PASS。脚本只管待办状态，
**不翻 ship_verdict / live_hardware_accessed**；证据只读取，不据此认定真机通过。
零依赖标准库；不连板、不碰口令；状态 JSON 原子写入。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent            # .workbuddy/scripts/md-console → 项目根
STATE = HERE / "unverified_state.json"
SOURCE_MD = ROOT / "docs" / "active" / "microduck-未验证项清单与下一步-2026-12-01.md"
EVIDENCE_ROOT = ROOT / ".workbuddy" / "evidence"
ALLOWED_PREFIXES = ("docs/", ".workbuddy/evidence/")
VALID_STATUS = ("todo", "done", "skip")


def _now() -> float:
    return time.time()


def _rel_path(p: str | Path) -> tuple[str, Path]:
    """把证据路径归一为项目内相对路径；拒绝越界/绝对/非白名单目录。"""
    raw = str(p).replace("\\", "/").strip()
    if not raw or raw.startswith("/") or re.match(r"^[A-Za-z]:", raw) or ".." in raw.split("/"):
        raise ValueError(f"证据路径越界：{raw}")
    rel = raw[2:] if raw.startswith("./") else raw
    if not rel.startswith(ALLOWED_PREFIXES):
        raise ValueError(f"证据须在 {ALLOWED_PREFIXES} 下：{rel}")
    return rel, ROOT / rel


def _fingerprint(evidences: list[str]) -> dict:
    """证据内容 hash 的组合指纹；路径和内容任一变都算指纹变。"""
    if not evidences:
        return {"sha256": None, "files": []}
    digests = []
    for rel in sorted(set(evidences)):
        _, full = _rel_path(rel)
        if not full.is_file():
            raise ValueError(f"证据文件不存在：{rel}")
        data = full.read_bytes()
        if not data:
            raise ValueError(f"证据文件为空：{rel}")
        digests.append(rel + "\0" + hashlib.sha256(data).hexdigest())
    combined = hashlib.sha256("\n".join(digests).encode("utf-8")).hexdigest()
    return {"sha256": combined, "files": sorted(set(evidences))}


def _load_state() -> dict:
    if not STATE.is_file():
        raise SystemExit(f"状态文件不存在，先跑 init：{STATE}")
    d = json.loads(STATE.read_text(encoding="utf-8"))
    if not isinstance(d, dict) or "items" not in d:
        raise SystemExit("状态文件结构损坏")
    return d


def _write_state(d: dict) -> None:
    """原子写入，避免半截 JSON。"""
    # 临时文件必须与目标同盘：os.replace 跨盘会失败（selftest 用系统临时目录时踩过）
    fd, tmp = tempfile.mkstemp(prefix="unverified-", suffix=".json", dir=str(STATE.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, STATE)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def cmd_init(args) -> int:
    """从源 md 的总览表提取条目；已有状态文件默认不覆盖（防手改丢失）。"""
    if STATE.is_file() and not args.force:
        print(f"状态文件已存在，未覆盖：{STATE}（要重建加 --force，会丢标记）", file=sys.stderr)
        return 2
    text = SOURCE_MD.read_text(encoding="utf-8")
    items = {}
    for line in text.splitlines():
        m = re.match(r"^\|\s*(U\d+)\s*\|([^|]*)\|([^|]*)\|([^|]*)\|", line)
        if not m:
            continue
        uid, title, _, prio = (x.strip() for x in m.groups())
        prio = prio.strip("* ")
        if prio not in ("P0", "P1", "P2", "P3", "P4"):
            continue
        items[uid] = {
            "title": title, "priority": prio, "status": "todo",
            "fingerprint": None, "marked_at": None, "reason": None,
            "regressed_at": None,
        }
    if not items:
        print("未能从源 md 提取条目，检查表格格式", file=sys.stderr)
        return 1
    d = {"schema": 1, "source_doc": str(SOURCE_MD.relative_to(ROOT).as_posix()),
         "note": "三态机状态；指纹=证据文件内容sha256；本文件不翻 ship_verdict",
         "items": items}
    _write_state(d)
    print(f"init: {len(items)} 项 → {STATE}")
    return 0


def cmd_list(args) -> int:
    d = _load_state()
    counts = {s: 0 for s in VALID_STATUS}
    for uid, it in d["items"].items():
        counts[it["status"]] = counts.get(it["status"], 0) + 1
        fp = it.get("fingerprint")
        tag = fp["sha256"][:10] if fp and fp.get("sha256") else "-"
        print(f"{uid}  {it['status']:4s}  {it['priority']}  fp={tag:10s}  {it['title']}")
    print("counts:", " ".join(f"{k}={v}" for k, v in counts.items()))
    return 0


def cmd_check(args) -> int:
    """核对指纹；失效项回退 todo。--dry-run 只报告不写盘。"""
    d = _load_state()
    regressed = []
    for uid, it in d["items"].items():
        if it["status"] not in ("done", "skip"):
            continue
        fp = it.get("fingerprint")
        if not fp or not fp.get("sha256"):
            continue  # 跳过项无证据可绑：不自动回退，需人工重评
        try:
            now_fp = _fingerprint(fp["files"])
            same = now_fp["sha256"] == fp["sha256"]
        except ValueError:
            same = False
        if not same:
            regressed.append(uid)
            if not args.dry_run:
                it["regressed_at"] = _now()
                it["status"] = "todo"
                it["fingerprint"] = None
                it["marked_at"] = None
    if regressed and not args.dry_run:
        _write_state(d)
    print(json.dumps({"verdict": "REGRESSED" if regressed else "STABLE",
                      "regressed": regressed, "dry_run": bool(args.dry_run),
                      "total": len(d["items"])}, ensure_ascii=False))
    return 0


def cmd_mark(args) -> int:
    """todo → done/skip；必须显式 --confirm（上游「要点两次」），done 必须有证据。"""
    d = _load_state()
    it = d["items"].get(args.id)
    if not it:
        print(f"未知 id：{args.id}", file=sys.stderr)
        return 2
    if not args.confirm:
        print("标记需二次确认：加 --confirm（表示已知后果，不自动翻出货状态）", file=sys.stderr)
        return 2
    if args.status == "done":
        if not args.evidence:
            print("done 必须提供至少一个证据文件 --evidence（COLLECTED != PASS）", file=sys.stderr)
            return 2
        try:
            fp = _fingerprint(args.evidence)
        except ValueError as e:
            print(str(e), file=sys.stderr)
            return 2
        it["fingerprint"] = fp
    else:
        if not args.reason:
            print("skip 必须写 --reason", file=sys.stderr)
            return 2
        fp = None
        try:
            if args.evidence:
                fp = _fingerprint(args.evidence)
        except ValueError as e:
            print(str(e), file=sys.stderr)
            return 2
        it["fingerprint"] = fp
    it["status"] = args.status
    it["reason"] = args.reason
    it["marked_at"] = _now()
    it["regressed_at"] = None
    _write_state(d)
    print(f"{args.id} → {args.status}（指纹={fp['sha256'][:10] if fp else '无'}）")
    return 0


def cmd_reset(args) -> int:
    d = _load_state()
    it = d["items"].get(args.id)
    if not it:
        return 2
    it.update(status="todo", fingerprint=None, marked_at=None, regressed_at=None,
              reason=args.reason or "人工重置")
    _write_state(d)
    print(f"{args.id} → todo")
    return 0


def _selftest() -> int:
    """全在临时副本上做，不碰真实 STATE；含负对照与元负对照。"""
    import shutil
    tmpd = Path(tempfile.mkdtemp(prefix="unverified-selftest-"))
    global STATE, ROOT, EVIDENCE_ROOT
    orig_state, orig_root = STATE, ROOT
    rows = []

    def row(name, got, expect):
        rows.append((name, got, expect))

    try:
        # 用临时项目根 + 临时证据目录，避免污染真实状态
        ROOT = tmpd
        (tmpd / ".workbuddy" / "evidence").mkdir(parents=True)
        STATE = tmpd / "state.json"
        ev = tmpd / ".workbuddy" / "evidence" / "u01.json"
        ev.write_text("evidence-v1", encoding="utf-8")
        d = {"schema": 1, "items": {"U01": {
            "title": "t", "priority": "P0", "status": "todo",
            "fingerprint": None, "marked_at": None, "reason": None, "regressed_at": None}}}
        _write_state(d)

        base = argparse.Namespace(id="U01", status="done", evidence=[".workbuddy/evidence/u01.json"],
                                  reason="", confirm=True)
        cmd_mark(base)
        s = _load_state()["items"]["U01"]
        row("mark_done", s["status"], "done")
        row("fingerprint_saved", bool(s["fingerprint"]["sha256"]), True)

        # 负对照 1：证据内容变 → check 必须回退 todo
        ev.write_text("evidence-v2-TAMPERED", encoding="utf-8")
        cmd_check(argparse.Namespace(dry_run=False))
        row("neg_evidence_changed", _load_state()["items"]["U01"]["status"], "todo")

        # 负对照 1b：--dry-run 只报告，不得写盘
        _write_state(d)
        cmd_mark(base)
        ev.write_text("evidence-v2b", encoding="utf-8")
        cmd_check(argparse.Namespace(dry_run=True))
        row("neg_dry_run_no_write", _load_state()["items"]["U01"]["status"], "done")

        # 负对照 2：未确认不得标记
        _write_state(d)
        no_confirm = argparse.Namespace(id="U01", status="done", evidence=[".workbuddy/evidence/u01.json"],
                                        reason="", confirm=False)
        rc = cmd_mark(no_confirm)
        row("neg_no_confirm", rc, 2)
        row("neg_no_confirm_no_change", _load_state()["items"]["U01"]["status"], "todo")

        # 负对照 3：done 无证据不得标记
        no_ev = argparse.Namespace(id="U01", status="done", evidence=[], reason="", confirm=True)
        row("neg_done_without_evidence", cmd_mark(no_ev), 2)

        # 负对照 4：路径越界证据被拒
        traverse = argparse.Namespace(id="U01", status="done", evidence=["../../etc/passwd"], reason="", confirm=True)
        row("neg_path_traversal", cmd_mark(traverse), 2)

        # 正对照：skip 可无证据但必须给 reason
        skip = argparse.Namespace(id="U01", status="skip", evidence=[], reason="暂不做", confirm=True)
        row("skip_with_reason", cmd_mark(skip), 0)
        row("skip_status", _load_state()["items"]["U01"]["status"], "skip")

        # 元负对照：若把指纹比较改成恒真，篡改证据就不回退 ⇒ 证明上面那条真在测指纹
        _write_state(d)
        cmd_mark(base)
        ev.write_text("evidence-v3", encoding="utf-8")
        cur = _fingerprint([".workbuddy/evidence/u01.json"])
        row("meta_neg_hash_differs", cur["sha256"] != _load_state()["items"]["U01"]["fingerprint"]["sha256"], True)
    finally:
        STATE, ROOT = orig_state, orig_root
        shutil.rmtree(tmpd, ignore_errors=True)

    ok = sum(g == e for _, g, e in rows)
    for name, got, expect in rows:
        print(f"  [{'ok' if got == expect else 'FAIL':4s}] {name:28s} expect={expect!s:6s} got={got!s}")
    print(f"SELFTEST {ok}/{len(rows)} {'ALL_PASS' if ok == len(rows) else 'FAILED'}")
    return 0 if ok == len(rows) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="未验证项三态机（去做/已完成/跳过 + 指纹）")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("init", help="从源 md 生成状态文件")
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=cmd_init)
    sub.add_parser("list", help="列出状态").set_defaults(fn=cmd_list)
    p = sub.add_parser("check", help="核对指纹，失效回退 todo")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(fn=cmd_check)
    p = sub.add_parser("mark", help="标记 done/skip（需 --confirm）")
    p.add_argument("id")
    p.add_argument("status", choices=["done", "skip"])
    p.add_argument("--evidence", action="append", default=[])
    p.add_argument("--reason", default="")
    p.add_argument("--confirm", action="store_true")
    p.set_defaults(fn=cmd_mark)
    p = sub.add_parser("reset", help="人工重置为 todo")
    p.add_argument("id")
    p.add_argument("--reason", default="")
    p.set_defaults(fn=cmd_reset)
    sub.add_parser("selftest", help="离线自检含负对照").set_defaults(fn=lambda a: _selftest())
    args = ap.parse_args()
    if not hasattr(args, "fn"):
        ap.print_help()
        return 2
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
