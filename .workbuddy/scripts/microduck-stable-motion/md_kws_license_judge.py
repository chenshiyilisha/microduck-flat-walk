#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KWS 模型许可证与本地制品判据（纯离线、零板写、零 intent）。

2026-12-12 据一手官方 API 复核：此前标为 UNRESOLVED 的 sherpa-onnx KWS 权重许可证
已经由作者/维护者明确为 Apache-2.0；但 tokens.txt / en.phone 的逐文件单独归属追问
（issue #3802 末条 2026-12-12T05:36:56Z）尚未得到单独答复。本工具把「已澄清」与
「未单独答复」分开判，防止把许可证澄清误读成声学唤醒已落地。
"""
import argparse
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
EV = ROOT / ".workbuddy/evidence/kws-license-20261212"
MODEL = ROOT / ".workbuddy/evidence/kws-model-20261212/modelscope-zh-en-3M"

ASSET_NAME = "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20.tar.bz2"
ASSET_SHA = "sha256:68447f4fbc67e70eee3a93961f36e81e98f47aef73ce7e7ca00885c6cd3616a6"
ASSET_SIZE = 32885699
REPO_HEAD = "afc4a534ef85f2db4f84f05ed78eaac385b3387e"
MODEL_ID = "pkufool/icefall-kws-zipformer-zh-en-3M-2025-12-20"
LICENSE = "Apache License 2.0"

MAINTAINER_LINE = "So both KWS models mentioned in the PR title use Apache 2.0."
AUTHOR_LINE = "I updated the license in modelscope repo (Apache 2.0)."

REQUIRED_FILES = [
    "README.md",
    "configuration.json",
    "onnx/encoder-epoch-13-avg-2-chunk-16-left-64.int8.onnx",
    "onnx/decoder-epoch-13-avg-2-chunk-8-left-64.onnx",
    "onnx/joiner-epoch-13-avg-2-chunk-8-left-64.int8.onnx",
    "data/lang_phone/tokens.txt",
    "data/lang_phone/g2p.dict",
]

SOURCES = {
    "issue3760": "https://api.github.com/repos/k2-fsa/sherpa-onnx/issues/3760",
    "issue3760_comments": "https://api.github.com/repos/k2-fsa/sherpa-onnx/issues/3760/comments",
    "issue3802": "https://api.github.com/repos/k2-fsa/sherpa-onnx/issues/3802",
    "issue3802_comments": "https://api.github.com/repos/k2-fsa/sherpa-onnx/issues/3802/comments",
    "release": "https://api.github.com/repos/k2-fsa/sherpa-onnx/releases/tags/kws-models",
    "modelscope": "https://www.modelscope.cn/api/v1/models/%s" % MODEL_ID,
    "verified": "2026-12-12",
}


def _sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _load(name):
    # API 证据文件名与 SOURCES 键保持一一对应；release 用官方 tag 名落盘。
    filename = {"release": "release_kws_models", "modelscope": "modelscope_meta"}.get(name, name)
    p = EV / (filename + ".json")
    return json.loads(p.read_text(encoding="utf-8"))


def _find_comment(comments, login, needle):
    for c in comments or []:
        if c.get("user", {}).get("login") == login and needle in c.get("body", ""):
            return c
    return None


def extract(data):
    """把原始 API JSON 归一成判据字段；缺字段一律 None，不猜测。"""
    i3760 = data["issue3760"]
    i3802 = data["issue3802"]
    ms = data["modelscope"]
    assets = data["release"].get("assets", [])
    asset = next((a for a in assets if a.get("name") == ASSET_NAME), None)
    author = _find_comment(data["issue3802_comments"], "pkufool", AUTHOR_LINE)
    maint = _find_comment(data["issue3802_comments"], "csukuangfj", MAINTAINER_LINE)
    last = (data["issue3802_comments"] or [])[-1]
    return {
        "issue3760_state": i3760.get("state"),
        "issue3760_closed_at": i3760.get("closed_at"),
        "issue3760_redirect": _find_comment(data["issue3760_comments"], "csukuangfj", "See #3802"),
        "issue3802_state": i3802.get("state"),
        "issue3802_closed_at": i3802.get("closed_at"),
        "author_license_comment": author,
        "maintainer_license_comment": maint,
        "last_comment_at": last.get("created_at"),
        "last_comment_asks_lexicon": ("tokens.txt" in last.get("body", "") and
                                      "en.phone" in last.get("body", "")),
        "modelscope_code": ms.get("Code"),
        "modelscope_license": ms.get("Data", {}).get("License"),
        "modelscope_readme": ms.get("Data", {}).get("ReadMeContent", ""),
        "modelscope_head": (ms.get("Data", {}).get("LatestCommitter") or {}).get("Id"),
        "asset": asset,
    }


def build_checks(x, files_present, head, readme_text):
    c = []

    def ck(name, ok, got=None, exp=None):
        c.append({"name": name, "ok": bool(ok), "got": got, "exp": exp})

    ck("issue3760_closed", x["issue3760_state"] == "closed", x["issue3760_state"], "closed")
    ck("issue3760_closed_20260810", x["issue3760_closed_at"] == "2026-08-10T08:07:58Z",
       x["issue3760_closed_at"], "2026-08-10T08:07:58Z")
    ck("issue3760_redirect_maintainer", x["issue3760_redirect"] is not None)
    ck("issue3802_closed", x["issue3802_state"] == "closed", x["issue3802_state"], "closed")
    ck("author_declared_apache2", x["author_license_comment"] is not None)
    ck("author_declared_on_20261008",
       (x["author_license_comment"] or {}).get("created_at") == "2026-10-08T05:01:51Z",
       (x["author_license_comment"] or {}).get("created_at"), "2026-10-08T05:01:51Z")
    ck("maintainer_confirmed_apache2", x["maintainer_license_comment"] is not None)
    ck("maintainer_confirmed_on_20261026",
       (x["maintainer_license_comment"] or {}).get("created_at") == "2026-10-26T12:22:56Z",
       (x["maintainer_license_comment"] or {}).get("created_at"), "2026-10-26T12:22:56Z")
    ck("modelscope_api_ok", x["modelscope_code"] == 200, x["modelscope_code"], 200)
    ck("modelscope_license_apache2", x["modelscope_license"] == LICENSE, x["modelscope_license"], LICENSE)
    ck("modelscope_readme_frontmatter", "license: " + LICENSE in x["modelscope_readme"])
    ck("release_asset_present", x["asset"] is not None)
    ck("release_asset_sha", (x["asset"] or {}).get("digest") == ASSET_SHA,
       (x["asset"] or {}).get("digest"), ASSET_SHA)
    ck("release_asset_size", (x["asset"] or {}).get("size") == ASSET_SIZE,
       (x["asset"] or {}).get("size"), ASSET_SIZE)
    # 逐文件 lexicon 追问未被答复：这是诚实边界，不能被误判为已答。
    ck("lexicon_explicit_answer_still_open",
       x["last_comment_at"] == "2026-12-12T05:36:56Z" and x["last_comment_asks_lexicon"],
       {"at": x["last_comment_at"], "asks": x["last_comment_asks_lexicon"]},
       {"at": "2026-12-12T05:36:56Z", "asks": True})
    # 本地制品
    ck("local_repo_head", head == REPO_HEAD, head, REPO_HEAD)
    ck("local_readme_license", "license: " + LICENSE in readme_text)
    missing = [f for f in REQUIRED_FILES if f not in files_present]
    ck("local_required_files", not missing, missing, [])
    return c


def baseline_fixture():
    author = {"user": {"login": "pkufool"}, "created_at": "2026-10-08T05:01:51Z", "body": AUTHOR_LINE}
    maint = {"user": {"login": "csukuangfj"}, "created_at": "2026-10-26T12:22:56Z", "body": MAINTAINER_LINE}
    redirect = {"user": {"login": "csukuangfj"}, "created_at": "2026-08-10T08:07:58Z", "body": "See #3802"}
    return {
        "issue3760": {"state": "closed", "closed_at": "2026-08-10T08:07:58Z"},
        "issue3760_comments": [redirect],
        "issue3802": {"state": "closed", "closed_at": "2026-10-26T12:23:00Z"},
        "issue3802_comments": [author, maint,
                               {"created_at": "2026-12-12T05:36:56Z",
                                "body": "could you confirm whether Apache-2.0 also covers the bundled tokens.txt and en.phone"}],
        "release": {"assets": [{"name": ASSET_NAME, "digest": ASSET_SHA, "size": ASSET_SIZE}]},
        "modelscope": {"Code": 200, "Data": {
            "License": LICENSE,
            "ReadMeContent": "---\nlicense: " + LICENSE + "\n---",
            "LatestCommitter": {"Id": REPO_HEAD},
        }},
    }


def selftest():
    checks = []

    def ck(name, ok):
        checks.append({"name": name, "ok": bool(ok)})

    base = baseline_fixture()
    x = extract(base)
    ok = build_checks(x, set(REQUIRED_FILES), REPO_HEAD, "license: " + LICENSE)
    ck("baseline_all_pass", all(c["ok"] for c in ok))

    def run(mut):
        d = json.loads(json.dumps(base))
        mut(d)
        return build_checks(extract(d), set(REQUIRED_FILES), REPO_HEAD, "license: " + LICENSE)

    ck("neg_issue_reopened", not all(c["ok"] for c in run(
        lambda d: d["issue3760"].__setitem__("state", "open"))))
    ck("neg_no_author_declaration", not all(c["ok"] for c in run(
        lambda d: d["issue3802_comments"].__setitem__(0, {"user": {"login": "someone"}, "body": "no", "created_at": ""}))))
    ck("neg_no_maintainer_confirmation", not all(c["ok"] for c in run(
        lambda d: d["issue3802_comments"].__setitem__(1, {"user": {"login": "someone"}, "body": "no", "created_at": ""}))))
    ck("neg_modelscope_license_changed", not all(c["ok"] for c in run(
        lambda d: d["modelscope"]["Data"].__setitem__("License", "MIT"))))
    ck("neg_asset_sha_changed", not all(c["ok"] for c in run(
        lambda d: d["release"]["assets"][0].__setitem__("digest", "sha256:" + "0" * 64))))
    ck("neg_lexicon_answered_false_claim", not all(c["ok"] for c in run(
        lambda d: d["issue3802_comments"][-1].__setitem__("created_at", "2026-10-26T12:22:56Z"))))
    ck("neg_missing_local_file", not all(c["ok"] for c in
       build_checks(x, set(REQUIRED_FILES[:-1]), REPO_HEAD, "license: " + LICENSE)))
    ck("neg_repo_head_mismatch", not all(c["ok"] for c in
       build_checks(x, set(REQUIRED_FILES), "0" * 40, "license: " + LICENSE)))
    ck("neg_readme_license_missing", not all(c["ok"] for c in
       build_checks(x, set(REQUIRED_FILES), REPO_HEAD, "no license here")))
    ck("check_count_ge_18", len(ok) >= 18)

    n = sum(1 for c in checks if c["ok"])
    print("SELFTEST %d/%d %s" % (n, len(checks), "ALL_PASS" if n == len(checks) else "FAIL"))
    for c in checks:
        if not c["ok"]:
            print("  FAIL %s" % c["name"])
    return n == len(checks)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out")
    args = ap.parse_args()
    if args.selftest:
        return 0 if selftest() else 4

    data = {name: _load(name) for name in SOURCES if name != "verified"}
    x = extract(data)
    present = {str(p.relative_to(MODEL)).replace("\\", "/")
               for p in MODEL.rglob("*") if p.is_file() and ".git" not in p.parts}
    head = (MODEL / ".git/refs/heads/master").read_text(encoding="utf-8").strip() \
        if (MODEL / ".git/refs/heads/master").exists() else None
    readme = (MODEL / "README.md").read_text(encoding="utf-8") \
        if (MODEL / "README.md").exists() else ""
    checks = build_checks(x, present, head, readme)
    ok = all(c["ok"] for c in checks)
    files = {}
    for rel in REQUIRED_FILES:
        p = MODEL / rel
        if p.exists():
            files[rel] = {"bytes": p.stat().st_size, "sha256": _sha256(p)}

    facts = {
        "provenance": "KWS_LICENSE_MODEL_JUDGE",
        "kind": "OFFLINE_LICENSE_AND_ARTIFACT_JUDGE",
        "verified": "2026-12-12",
        "sources": SOURCES,
        "model": {"id": MODEL_ID, "local_path": str(MODEL.relative_to(ROOT)), "head": head,
                  "files": files},
        "license": {
            "weights": "APACHE-2.0_CONFIRMED_BY_AUTHOR_AND_MAINTAINER",
            "repository": "APACHE-2.0_FIELD_AND_README_FRONTMATTER",
            "commercial_use": "PERMITTED_UNDER_APACHE-2.0_DECLARATION_NOT_LEGAL_ADVICE",
            "lexicon_separate_answer": "UNANSWERED_2026-12-12",
            "asset_digest": (x["asset"] or {}).get("digest"),
        },
        "evidence_chain": {
            "issue3760": {"state": x["issue3760_state"], "closed_at": x["issue3760_closed_at"],
                          "redirect": (x["issue3760_redirect"] or {}).get("body")},
            "author_comment": x["author_license_comment"],
            "maintainer_comment": x["maintainer_license_comment"],
            "last_comment_at": x["last_comment_at"],
        },
        "checks": checks,
        "n_checks": len(checks),
        "n_pass": sum(1 for c in checks if c["ok"]),
        "n_fail": sum(1 for c in checks if not c["ok"]),
        "safety": {"board_write": False, "flash": False, "intent": False,
                   "torque": False, "sound": False, "suspend": False},
        "honesty": (
            "许可证已由模型作者 pkufool(2026-10-07 UTC+8)与维护者 csukuangfj(2026-10-26) "
            "一手确认为 Apache-2.0，ModelScope API License 字段与仓库 README front matter 一致；"
            "但 tokens.txt/en.phone 逐文件归属追问在 2026-12-12 末条仍无单独答复，商用留档需保留该 caveat。"
            "本地模型克隆成功只证明制品到位，不证明声学唤醒可用：KWS 未在板上跑、未测唤醒词/误唤醒，"
            "suspend 后 SoC 停摆仍不能跑 KWS，语音唤醒只在浅待机成立。站立物理门未碰。"
        ),
        "verdict": "KWS_LICENSE_CLEARED_APACHE2" if ok else "KWS_LICENSE_UNVERIFIED",
    }
    text = json.dumps(facts, ensure_ascii=False, indent=2, sort_keys=True)
    if args.out:
        p = pathlib.Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        print("[evidence] %s" % p)
    print(text[:2600])
    return 0 if ok else 4


if __name__ == "__main__":
    raise SystemExit(main())
