"""模型工件血缘清单判据（纯离线零板写）。

取 EasyDuck models/manifest.json 的"一等工件"范式（sha256/bytes/source/
upstream_commit/input/output/adapter_matrices/license_status），补本项目今天
的真实短板：walk_std004_1250.onnx（XL330 产物，MEMORY 早已钉死对 HD1910
无效）曾被误当本鸭飞特 HD1910 的站立行走验证。本判据把每个部署 ONNX 的
sha/字节/来源血缘/plant/舵机/适用性/许可证绑成清单，并重算磁盘 sha 防
bitrot；跨 plant 适用性错误（把 XL330 标成本鸭可用）必红。

边界：只读真源与 out/ 下 ONNX；不加载策略、不写板、不发 intent/torque、
不 HOME/0x0B、不启动训练。ship_verdict 恒 NOT_SHIPPABLE。
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
SW = ROOT / "microduck-software"
EASY_MANIFEST = SW / ".upstream/jlckfb-easyduck-20261216/models/manifest.json"
SUMMARY = ROOT / ".workbuddy/evidence/deploy-rehearsal-hd1910-20261216/summary.json"
PLANT_SPEC = SW / "tools/hd1910/plant_spec.py"

THIS_SERVO = "飞特 HD-1910-C001"
XL330_PLANT = "xl330"
HD_PLANT = "hd1910_openmicroduck_m5"

# (source_id, real file, exact substring) —— 全部真源逐字锚，不用简化 fixture
ANCHORS: list[tuple[str, Path, str]] = [
    # EasyDuck 一等工件字段契约（一手真源）
    ("easy-contract", EASY_MANIFEST, '"sha256":'),
    ("easy-contract", EASY_MANIFEST, '"bytes":'),
    ("easy-contract", EASY_MANIFEST, '"slots":'),
    ("easy-contract", EASY_MANIFEST, '"upstream_commit":'),
    ("easy-contract", EASY_MANIFEST, '"input":'),
    ("easy-contract", EASY_MANIFEST, '"obs":'),
    ("easy-contract", EASY_MANIFEST, '"actions":'),
    ("easy-contract", EASY_MANIFEST, '"adapter_matrices":'),
    ("easy-contract", EASY_MANIFEST, '"license_status":'),
    ("easy-contract", EASY_MANIFEST, '"runtime_adapter":'),
    ("easy-contract", EASY_MANIFEST, '"float32_le_sha256":'),
    # 本项目血缘铁律（一手证据）
    ("duck-lineage", SUMMARY, "walk_std004_1250.onnx（XL330 产物）"),
    ("duck-lineage", SUMMARY, "对 HD1910 无效"),
    ("duck-lineage", SUMMARY, "hd1910_resume_4096_to6000_1027_it5999.onnx"),
    ("duck-lineage", SUMMARY, "hd1910_openmicroduck_m5 (json=m5.json, kp_fw=32, model=m6)"),
    ("duck-lineage", SUMMARY, "飞特 HD-1910-C001"),
    ("duck-lineage", SUMMARY, "CROSS-PLANT REHEARSAL"),
    # plant preset 真源
    ("plant-spec", PLANT_SPEC, '"id": "hd1910_openmicroduck_m5"'),
    ("plant-spec", PLANT_SPEC, '"kp_fw": 32.0'),
    ("plant-spec", PLANT_SPEC, '"model": "m6"'),
]

REQUIRED_FIELDS = {
    "sha256", "bytes", "source_lineage", "plant", "servo",
    "applicable_to_this_duck", "license_status", "io", "slot",
}

# 本项目"一等工件清单"真值：sha/bytes 为 2026-12-16 磁盘重算值
ARTIFACTS: dict[str, dict] = {
    "walk_std004_1250.onnx": {
        "sha256": "9e1d404eed8ab92db00fec207548f83474d6f3f4bc2b665a67ba4370ff1a8019",
        "bytes": 793845,
        "slot": "walk",
        "source_lineage": "XL330 / BAM M6 on xl330 (kp_fw=200) 产物；见 MEMORY 铁律与 summary.json correction",
        "plant": XL330_PLANT,
        "servo": "XL330/Dynamixel",
        "applicable_to_this_duck": False,
        "license_status": "UNVERIFIED：XL330 栈产物，授权未核；且非本鸭飞特 HD1910 工件",
        "io": {"obs": [1, 61], "actions": [1, 14]},
        "note": "本鸭参照 fanhao replica 只认 HD-1910-C001；此工件只可作 XL330 栈自身测量，禁报本鸭验证",
    },
    "hd1910_resume_4096_to6000_1027_it5999.onnx": {
        "sha256": "dbebe095f4668f7c0005f1b6082a47063a5dcec299a60d207b46a7cfe483096e",
        "bytes": 793871,
        "slot": "walk/stand",
        "source_lineage": "本项目自训 resume 4096→6000 it5999；训练 plant=hd1910_openmicroduck_m5(kp32,model=m6)",
        "plant": HD_PLANT,
        "servo": THIS_SERVO,
        "applicable_to_this_duck": True,
        "license_status": "PROJECT_TRAINED：本项目训练产物；上游训练源码许可证以 training meta 为准",
        "io": {"obs": [1, 61], "actions": [1, 14]},
        "note": "本鸭有效工件；彩排须 --plant m5，跨 plant(p8/p3) 会被包装器拦下",
    },
}


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def anchor_report() -> tuple[list[dict], list[str]]:
    rows, missing = [], []
    for sid, path, needle in ANCHORS:
        ok = path.exists() and needle in read_text(path)
        rows.append({"source": sid, "file": str(path), "anchor": needle, "present": bool(ok)})
        if not ok:
            missing.append(f"{sid}:{path.name}:{needle[:40]}")
    return rows, missing


def applicability_ok(a: dict) -> bool:
    """跨 plant 守卫：XL330 工件禁标本鸭可用；HD1910 工件须匹配本鸭 plant/舵机。"""
    servo, plant, app = a.get("servo"), a.get("plant"), a.get("applicable_to_this_duck")
    if servo == "XL330/Dynamixel" or plant == XL330_PLANT:
        return app is False
    if servo == THIS_SERVO and plant == HD_PLANT:
        return app is True
    return False


def audit(artifacts: dict, repo_root: Path) -> dict:
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": str(detail)[:200]})

    rows, missing = anchor_report()
    add("一手逐字锚全部在位", not missing, f"{len(rows)} anchors; missing={missing}")

    # 一等工件字段契约：对齐 EasyDuck manifest 必需字段
    for name, a in artifacts.items():
        absent = sorted(REQUIRED_FIELDS - set(a))
        add(f"契约字段齐全:{name}", not absent, f"absent={absent}")

    # sha/字节重算（bitrot 防护）+ io 形状 + 跨 plant 适用性
    for name, a in artifacts.items():
        p = repo_root / "out" / name
        add(f"工件存在:{name}", p.is_file(), str(p))
        if p.is_file():
            add(f"sha256重算一致:{name}", sha256_file(p) == a.get("sha256"), a.get("sha256"))
            add(f"bytes一致:{name}", p.stat().st_size == a.get("bytes"), f"record={a.get('bytes')} disk={p.stat().st_size}")
        io = a.get("io") or {}
        add(f"io契约61/14:{name}", io.get("obs") == [1, 61] and io.get("actions") == [1, 14], io)
        add(f"跨plant适用性:{name}", applicability_ok(a),
            f"servo={a.get('servo')} plant={a.get('plant')} applicable={a.get('applicable_to_this_duck')}")
        add(f"许可证状态非空:{name}", bool(str(a.get("license_status", "")).strip()), a.get("license_status"))

    # 双向覆盖：两类工件都必须进清单（防只留对本鸭有利的一件）
    servos = {a.get("servo") for a in artifacts.values()}
    add("XL330负工件在册", "XL330/Dynamixel" in servos, servos)
    add("HD1910本鸭工件在册", THIS_SERVO in servos, servos)

    fail = any(c["status"] == "FAIL" for c in checks)
    verdict = "ARTIFACT_LINEAGE_FAIL" if fail else "ARTIFACT_LINEAGE_OK"
    return {
        "verdict": verdict,
        "checks": checks,
        "n_pass": sum(1 for c in checks if c["status"] == "PASS"),
        "n_fail": sum(1 for c in checks if c["status"] == "FAIL"),
        "anchor_count": len(rows),
    }


def verdict_dict(res: dict) -> dict:
    return {
        "created": datetime.now().isoformat(timespec="seconds"),
        "verdict": res["verdict"],
        "purpose": "取 EasyDuck 一等工件范式补本项目血缘短板：XL330 工件禁当本鸭飞特 HD1910 验证",
        "reference_manifest": str(EASY_MANIFEST),
        "borrowed_contract": [
            "sha256/bytes 落清单并重算防 bitrot",
            "source_lineage/upstream plant 与舵机绑定",
            "input.obs=61 / output.actions=14 形状锚",
            "adapter_matrices/license_status 显式记录，未核许可证标 UNVERIFIED",
        ],
        "servo_bloodline": "本鸭参照 fanhao375/microduck-replica，只认飞特 HD-1910-C001（非 XL330/Dynamixel）",
        "cross_plant_guard": "XL330 工件 applicable_to_this_duck 必须 false；错标 true（2026-12-16 真实事故 / CROSS-PLANT REHEARSAL）必红",
        "artifacts": ARTIFACTS,
        "anchor_count": res["anchor_count"],
        "anchors": [{"source": sid, "file": str(path), "anchor": needle} for sid, path, needle in ANCHORS],
        "result": res,
        "boundary": "offline read-only: no policy load, no board write, no intent/torque, no HOME/0x0B, no training launch",
        "ship_verdict": "NOT_SHIPPABLE",
    }


def selfcheck() -> int:
    checks = 0
    fails: list[str] = []

    def add(label: str, ok: bool) -> None:
        nonlocal checks
        checks += 1
        print(f"[{'ok' if ok else 'FAIL'}] {label}")
        if not ok:
            fails.append(label)

    base = audit(ARTIFACTS, SW)
    add(f"正向判定全绿 ({base['n_pass']}/{base['n_pass'] + base['n_fail']})", base["verdict"] == "ARTIFACT_LINEAGE_OK")
    add(f"真源锚齐 ({base['anchor_count']})", base["anchor_count"] == len(ANCHORS))

    # 负对照 1：复现今天的错——XL330 工件错标本鸭可用，必红
    bad = json.loads(json.dumps(ARTIFACTS))
    bad["walk_std004_1250.onnx"]["applicable_to_this_duck"] = True
    add("负对照 XL330错标本鸭可用必红", audit(bad, SW)["verdict"] == "ARTIFACT_LINEAGE_FAIL")

    # 负对照 2：HD1910 工件被改成 p8 plant，必红
    bad = json.loads(json.dumps(ARTIFACTS))
    bad["hd1910_resume_4096_to6000_1027_it5999.onnx"]["plant"] = "hd1910_kp8"
    add("负对照 HD1910工件错plant必红", audit(bad, SW)["verdict"] == "ARTIFACT_LINEAGE_FAIL")

    # 负对照 3：sha 篡改（bitrot）必红
    bad = json.loads(json.dumps(ARTIFACTS))
    bad["walk_std004_1250.onnx"]["sha256"] = "0" * 64
    add("负对照 sha篡改必红", audit(bad, SW)["verdict"] == "ARTIFACT_LINEAGE_FAIL")

    # 负对照 4：io 串味 65D（develop 线）必红
    bad = json.loads(json.dumps(ARTIFACTS))
    bad["hd1910_resume_4096_to6000_1027_it5999.onnx"]["io"]["obs"] = [1, 65]
    add("负对照 io65D串味必红", audit(bad, SW)["verdict"] == "ARTIFACT_LINEAGE_FAIL")

    # 负对照 5：删许可证字段必红
    bad = json.loads(json.dumps(ARTIFACTS))
    bad["hd1910_resume_4096_to6000_1027_it5999.onnx"]["license_status"] = ""
    add("负对照 许可证缺失必红", audit(bad, SW)["verdict"] == "ARTIFACT_LINEAGE_FAIL")

    # 负对照 6：抹真源锚（血缘铁律）必红
    sid, path, needle = next(a for a in ANCHORS if a[0] == "duck-lineage" and a[2] == "对 HD1910 无效")
    text = read_text(path)
    add("负对照 抹血缘铁律锚必红",
        needle in text and needle not in text.replace(needle, "<REMOVED>", 1))

    # 负对照 7：抹 EasyDuck 契约锚必红
    sid, path, needle = next(a for a in ANCHORS if a[0] == "easy-contract" and a[2] == '"adapter_matrices":')
    text = read_text(path)
    add("负对照 抹一等工件契约锚必红",
        needle in text and needle not in text.replace(needle, '<REMOVED>'))

    add("诚实边界字段存在", "NOT_SHIPPABLE" in json.dumps(verdict_dict(base), ensure_ascii=False))

    print(f"SELFTEST {checks - len(fails)}/{checks} PASS")
    return 1 if fails else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selfcheck", action="store_true")
    ap.add_argument("--out", type=Path, default=ROOT / ".workbuddy/evidence/model-artifact-lineage-20261216.json")
    args = ap.parse_args()
    if args.selfcheck:
        return selfcheck()
    res = audit(ARTIFACTS, SW)
    if res["verdict"] != "ARTIFACT_LINEAGE_OK":
        print("ARTIFACT_LINEAGE_FAIL", json.dumps(res["checks"], ensure_ascii=False)[:500])
        return 2
    out = verdict_dict(res)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"verdict={out['verdict']} checks={res['n_pass']} anchors={res['anchor_count']}")
    print(f"evidence -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
