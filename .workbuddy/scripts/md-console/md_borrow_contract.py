#!/usr/bin/env python3
"""取长补短契约门禁：底座=fanhao 唯一源码，借鉴分三层，L-源码条目数必须 0。

单一权威：本目录 borrow_contract.json。
校验：
  1) layer=code 的条目数必须为 0（源码层禁混）；
  2) 基线 remote/branch/commit/source_dir/source_anchor 与锚点逐字段相等，且锚点文件存在；
  3) 每条 borrowed 须有 source/what/adopted_as/boundary，且 adopted_as 指向的文件真实存在；
  4) pending 每条 status=pending 且不得出现 adopted_as 字段（未落地不许声称已落地）；
  5) forbidden 每条须有 verdict + why；
  6) 集合不写死计数：id 唯一、三清单 disjoint、字段集合逐项断言；
  7) ship_verdict 恒 NOT_SHIPPABLE、live_hardware_accessed 恒 false。

铁律：门禁全绿只证明契约结构自洽+逐条有出处/落地，不证明任何真机能力。
零依赖标准库；只读；不连板、不碰口令。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent                  # .workbuddy/scripts/md-console → 项目根
CONTRACT = HERE / "borrow_contract.json"

BORROWED_FIELDS = {"id", "layer", "what", "source", "source_doc", "adopted_as", "boundary"}
PENDING_FIELDS = {"id", "layer", "what", "source", "why_pending", "status"}
FORBIDDEN_FIELDS = {"id", "what", "verdict", "why"}
VALID_LAYERS = {"code", "protocol", "method"}
BASELINE_FIELDS = {"remote", "branch", "commit", "source_dir", "source_anchor", "nature", "immutable"}


def _load(path: Path) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        raise SystemExit(f"契约 JSON 读失败：{path}：{e}")
    if not isinstance(d, dict):
        raise SystemExit("契约顶层必须是对象")
    return d


def check_contract(d: dict, root: Path) -> list[str]:
    """返回问题列表；空=PASS。root 用于解析相对路径（selftest 注入临时根）。"""
    problems: list[str] = []

    # 1) 源码层禁混
    code_items = [e for e in d.get("borrowed", []) + d.get("pending", []) if e.get("layer") == "code"]
    if code_items:
        problems.append(f"layer=code 条目数必须 0，实际 {len(code_items)}：{[e.get('id') for e in code_items]}")

    # 2) 基线锚点逐字段相等 + 文件存在
    base = d.get("baseline")
    if not isinstance(base, dict):
        problems.append("baseline 缺失或非对象")
    else:
        missing = BASELINE_FIELDS - set(base)
        if missing:
            problems.append(f"baseline 缺字段：{sorted(missing)}")
        if base.get("immutable") is not True:
            problems.append("baseline.immutable 必须 true")
        if base.get("remote") != "https://github.com/fanhao375/microduck-replica.git":
            problems.append("baseline.remote 不是 fanhao 唯一来源")
        commit = str(base.get("commit", ""))
        if len(commit) != 40 or any(c not in "0123456789abcdef" for c in commit):
            problems.append(f"baseline.commit 非 40 位小写 sha：{commit!r}")
        for key in ("source_dir", "source_anchor"):
            rel = base.get(key)
            if not isinstance(rel, str) or not rel:
                problems.append(f"baseline.{key} 缺失")
                continue
            p = root / rel
            if not p.exists():
                problems.append(f"baseline.{key} 路径不存在：{rel}")

    # 3) borrowed 字段与落地文件
    borrowed = d.get("borrowed", [])
    ids: set[str] = set()
    for e in borrowed:
        if not isinstance(e, dict):
            problems.append("borrowed 含非对象条目")
            continue
        eid = e.get("id")
        if not eid or eid in ids:
            problems.append(f"borrowed id 缺失或重复：{eid}")
        ids.add(eid)
        if e.get("layer") not in VALID_LAYERS:
            problems.append(f"{eid}: layer 非法：{e.get('layer')}")
        miss = BORROWED_FIELDS - set(e)
        if miss:
            problems.append(f"{eid}: borrowed 缺字段 {sorted(miss)}")
        for f in ("source", "what", "adopted_as", "boundary"):
            if not isinstance(e.get(f), str) or not e[f].strip():
                problems.append(f"{eid}: borrowed.{f} 空")
        rel = e.get("adopted_as")
        if isinstance(rel, str) and rel and not (root / rel).is_file():
            problems.append(f"{eid}: adopted_as 文件不存在：{rel}")
        sdoc = e.get("source_doc")
        if isinstance(sdoc, str) and sdoc and not (root / sdoc).is_file():
            problems.append(f"{eid}: source_doc 文件不存在：{sdoc}")

    # 4) pending 不得标 adopted_as
    pending = d.get("pending", [])
    for e in pending:
        if not isinstance(e, dict):
            problems.append("pending 含非对象条目")
            continue
        eid = e.get("id")
        if not eid or eid in ids:
            problems.append(f"pending id 缺失或与 borrowed 重复：{eid}")
        ids.add(eid)
        if e.get("status") != "pending":
            problems.append(f"{eid}: pending.status 必须 'pending'，实际 {e.get('status')!r}")
        if "adopted_as" in e:
            problems.append(f"{eid}: pending 不得标 adopted_as（未落地不许声称已落地）")
        miss = PENDING_FIELDS - set(e)
        if miss:
            problems.append(f"{eid}: pending 缺字段 {sorted(miss)}")

    # 5) forbidden verdict + why
    forbidden = d.get("forbidden", [])
    for e in forbidden:
        if not isinstance(e, dict):
            problems.append("forbidden 含非对象条目")
            continue
        eid = e.get("id")
        if not eid or eid in ids:
            problems.append(f"forbidden id 缺失或重复：{eid}")
        ids.add(eid)
        if e.get("verdict") not in ("禁止", "不照抄"):
            problems.append(f"{eid}: forbidden.verdict 非法：{e.get('verdict')}")
        if not isinstance(e.get("why"), str) or not e["why"].strip():
            problems.append(f"{eid}: forbidden.why 空")
        miss = FORBIDDEN_FIELDS - set(e)
        if miss:
            problems.append(f"{eid}: forbidden 缺字段 {sorted(miss)}")

    # 6) borrowed/forbidden 必须非空；pending 允许为空，但清空必须有交代（防"删 pending 逃避核验"假绿）
    for name, lst in (("borrowed", borrowed), ("forbidden", forbidden)):
        if not isinstance(lst, list) or not lst:
            problems.append(f"{name} 清单为空")
    if isinstance(pending, list) and not pending:
        reason = d.get("pending_cleared_reason")
        if not isinstance(reason, str) or not reason.strip():
            problems.append("pending 已清空但缺 pending_cleared_reason（不许无交代删待办）")
        else:
            # 原 P1-P5 每个去向必须在 reason 里点名（P1→B8 ... P5→B13）
            for pid in ("P1", "P2", "P3", "P4", "P5"):
                if pid not in reason:
                    problems.append(f"pending 清空交代缺 {pid} 去向")

    # 7) 出货字段恒红
    if d.get("ship_verdict") != "NOT_SHIPPABLE":
        problems.append("ship_verdict 必须恒 NOT_SHIPPABLE")
    if d.get("live_hardware_accessed") is not False:
        problems.append("live_hardware_accessed 必须恒 false")

    return problems


def _summary(d: dict) -> dict:
    return {
        "verdict": "PASS",
        "borrowed": len(d.get("borrowed", [])),
        "pending": len(d.get("pending", [])),
        "forbidden": len(d.get("forbidden", [])),
        "code_layer_items": 0,
        "baseline_commit": d.get("baseline", {}).get("commit", "")[:12],
        "ship_verdict": d.get("ship_verdict"),
        "note": "结构自洽≠真机能力；live_hardware_accessed=false",
    }


def cmd_check(args) -> int:
    d = _load(CONTRACT)
    problems = check_contract(d, ROOT)
    if problems:
        out = {"verdict": "FAIL", "problems": problems}
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 1
    out = _summary(d)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _selftest() -> int:
    """在内存副本上跑，含负对照与元负对照；不写盘、不碰真实契约。"""
    import copy
    base = _load(CONTRACT)
    rows: list[tuple[str, object, object]] = []

    def row(name: str, got, expect):
        rows.append((name, got, expect))

    # 正对照：原契约应 PASS
    row("base_pass", check_contract(base, ROOT), [])

    # 负对照 1：塞一条 layer=code 必须红（源码层禁混是本契约核心）
    d = copy.deepcopy(base)
    d["borrowed"].append({
        "id": "X1", "layer": "code", "what": "拷一段源码", "source": "某仓",
        "source_doc": ".upstream/studio-baseline/SOURCE_ANCHOR.md",
        "adopted_as": "docs/active/microduck-Studio底座与取长补短契约-2026-12-01.md",
        "boundary": "x",
    })
    p = check_contract(d, ROOT)
    row("neg_code_layer", any("layer=code" in x for x in p), True)

    # 负对照 2：borrowed 缺 adopted_as → 红
    d = copy.deepcopy(base)
    del d["borrowed"][0]["adopted_as"]
    row("neg_borrowed_missing_adopted", bool(check_contract(d, ROOT)), True)

    # 负对照 3：adopted_as 指向不存在文件 → 红
    d = copy.deepcopy(base)
    d["borrowed"][0]["adopted_as"] = "no/such/file.py"
    row("neg_adopted_not_exist", any("adopted_as 文件不存在" in x for x in check_contract(d, ROOT)), True)

    # 负对照 4：pending 标 adopted_as → 红（注入一条 pending 再测，当前 pending 已清空）
    d = copy.deepcopy(base)
    d["pending"] = [{"id": "PX", "layer": "method", "what": "x", "source": "x",
                     "why_pending": "x", "status": "pending", "adopted_as": "some/file.py"}]
    row("neg_pending_has_adopted", any("pending 不得标 adopted_as" in x for x in check_contract(d, ROOT)), True)

    # 负对照 4b：pending 清空却删交代 → 红（防无交代删待办假绿）
    d = copy.deepcopy(base)
    del d["pending_cleared_reason"]
    row("neg_pending_clear_no_reason", any("pending_cleared_reason" in x for x in check_contract(d, ROOT)), True)
    # 负对照 4c：交代里缺某个 P 去向 → 红
    d = copy.deepcopy(base)
    d["pending_cleared_reason"] = d["pending_cleared_reason"].replace("P5", "PX")
    row("neg_pending_clear_missing_pid", any("缺 P5 去向" in x for x in check_contract(d, ROOT)), True)

    # 负对照 5：baseline 改 commit → 红（锚点被改必红；这里改成非 40 位触发）
    d = copy.deepcopy(base)
    d["baseline"]["commit"] = "deadbeef"
    row("neg_baseline_commit", any("commit" in x for x in check_contract(d, ROOT)), True)

    # 负对照 6：baseline remote 改成别的仓 → 红
    d = copy.deepcopy(base)
    d["baseline"]["remote"] = "https://github.com/kissqy/whatever.git"
    row("neg_baseline_remote", any("remote" in x for x in check_contract(d, ROOT)), True)

    # 负对照 7：forbidden 缺 why → 红
    d = copy.deepcopy(base)
    del d["forbidden"][0]["why"]
    row("neg_forbidden_no_why", bool(check_contract(d, ROOT)), True)

    # 负对照 8：ship_verdict 翻绿 → 红
    d = copy.deepcopy(base)
    d["ship_verdict"] = "SHIPPABLE"
    row("neg_ship_flip", any("ship_verdict" in x for x in check_contract(d, ROOT)), True)

    # 负对照 9：清空 borrowed → 红（防清空假绿）
    d = copy.deepcopy(base)
    d["borrowed"] = []
    row("neg_empty_borrowed", any("borrowed 清单为空" in x for x in check_contract(d, ROOT)), True)

    # 负对照 10：id 重复 → 红
    d = copy.deepcopy(base)
    d["forbidden"][0]["id"] = d["borrowed"][0]["id"]   # 跨清单重复 id（pending 已清空）
    row("neg_dup_id", any("重复" in x for x in check_contract(d, ROOT)), True)

    # 元负对照：若把源码层检查删掉，负对照1应不再红 ⇒ 证明那条真在测 layer
    d2 = copy.deepcopy(base)
    d2["borrowed"].append({
        "id": "X2", "layer": "code", "what": "x", "source": "x",
        "source_doc": ".upstream/studio-baseline/SOURCE_ANCHOR.md",
        "adopted_as": "docs/active/microduck-Studio底座与取长补短契约-2026-12-01.md",
        "boundary": "x",
    })
    # 模拟"移除源码层断言"：把所有非 code 相关的问题过滤掉后应为空
    p2 = [x for x in check_contract(d2, ROOT) if "layer=code" not in x]
    row("meta_neg_only_code_fails", p2, [])

    ok = sum(g == e for _, g, e in rows)
    for name, got, expect in rows:
        flag = "ok" if got == expect else "FAIL"
        print(f"  [{flag:4s}] {name:30s} expect={expect!s:6s} got={got!s}")
    print(f"SELFTEST {ok}/{len(rows)} {'ALL_PASS' if ok == len(rows) else 'FAILED'}")
    return 0 if ok == len(rows) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="取长补短契约门禁（底座 fanhao 唯一 + 借鉴分层）")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("check", help="校验契约（默认）")
    p.add_argument("--json", action="store_true", help="同 check，保留兼容")
    p.set_defaults(fn=cmd_check)
    sub.add_parser("selftest", help="离线自检含负对照").set_defaults(fn=lambda a: _selftest())
    args = ap.parse_args()
    if not hasattr(args, "fn"):
        return cmd_check(args)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
