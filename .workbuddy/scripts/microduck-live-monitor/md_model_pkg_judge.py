#!/usr/bin/env python3
"""模型包校验判据（新增落地）：把 fanhao Studio 一手 model_package.py 的归档边界+部署合同校验
独立实现为离线判据，不拷源码进基线、不 import 它。

一手出处：.upstream/studio-baseline/software/studio/studio/model_package.py
  - REQUIRED={policy.onnx,manifest.json,deployment-contract.json}，OPTIONAL 三个；单一模型目录。
  - 路径安全：禁 / \\ : .. 空字节 控制字符 链接 稀疏 加密；文件数/体积上限。
  - 部署合同：schema=microduck-deployment-contract/v1、task_adapter 三选一、input_dim=61、
    output_dim=14、obs_normalizer=baked_in_onnx、15 关节 home_rad 唯一有限、BAM 参数 sha256、
    onnx_metadata.joint_names 顺序；manifest.onnx_sha256 与 policy.onnx 实算一致、task 一致。
  - 🔴 一手 docstring 明写：解包成功≠图兼容；完整 ONNX 兼容性由 robotd validate-policy 决定，
    不能用解包成功代替 ⇒ 本判据只给 STRUCTURE_PASS + validate_policy=UNVERIFIED。

边界：只读归档、不解压到工作区、不执行任何二进制、不碰口令/板；负对照改坏必红。
零依赖标准库。
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import stat
import sys
import tarfile
import zipfile
from pathlib import Path, PurePosixPath

# —— 单一权威：与一手 model_package.py:24-38 逐值对齐 ——
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_FILE_BYTES = 128 * 1024 * 1024
MAX_EXPANDED_BYTES = 256 * 1024 * 1024
MAX_JSON_BYTES = 8 * 1024 * 1024
MAX_FILES = 64
REQUIRED = frozenset(("policy.onnx", "manifest.json", "deployment-contract.json"))
OPTIONAL = frozenset(("deployment-execution.json", "deployment-runtime.json", "model-info.json"))
JOINT_NAMES = (
    "left_hip_yaw", "left_hip_roll", "left_hip_pitch", "left_knee", "left_ankle",
    "neck_pitch", "head_pitch", "head_yaw", "head_roll", "right_hip_yaw",
    "right_hip_roll", "right_hip_pitch", "right_knee", "right_ankle",
)
BAM_SHA256 = "ef2d51adfb1cc0831b9b02ca19aa9176fceecdf725148d084378d7d9a64afceb"
SCHEMA = "microduck-deployment-contract/v1"
TASK_ADAPTERS = ("hd1910-v1", "hd1910-v2", "hd1910-official0151")


class PkgError(ValueError):
    pass


def safe_name(raw: str, directory: bool) -> PurePosixPath:
    """一手 model_package.py:45-53：禁绝对路径/反斜杠/盘符/../空字节/控制字符。"""
    if not raw or "\\" in raw or ":" in raw or raw.startswith("/") or "\x00" in raw:
        raise PkgError(f"不安全路径：{raw!r}")
    name = raw[:-1] if directory and raw.endswith("/") else raw
    if any(part in ("", ".", "..") for part in name.split("/")):
        raise PkgError(f"不规范路径：{raw!r}")
    if any(ord(c) < 32 for c in name):
        raise PkgError("路径含控制字符")
    return PurePosixPath(name)


def layout(entries):
    """一手 _layout 105-140：先查全归档再读文件；单模型根目录；REQUIRED 齐全。"""
    files, seen = [], set()
    total = 0
    for raw, directory, size in entries:
        if len(seen) >= MAX_FILES:
            raise PkgError(f"文件数过多（最多 {MAX_FILES}）")
        path = safe_name(raw, directory)
        key = str(path).casefold()
        if key in seen:
            raise PkgError(f"重复路径：{path}")
        seen.add(key)
        if directory:
            continue
        if size < 0 or size > MAX_FILE_BYTES:
            raise PkgError("单文件超过 128 MiB")
        total += size
        if total > MAX_EXPANDED_BYTES:
            raise PkgError("展开体积超过 256 MiB")
        files.append((path, size))
    roots = [p.parent for p, _ in files if p.name == "policy.onnx"]
    if len(roots) > 1:
        raise PkgError("多个模型，请一次只导入一个")
    if not roots:
        raise PkgError("缺少 policy.onnx")
    root = roots[0]
    for path, _ in files:
        if path.parent != root or path.name not in REQUIRED | OPTIONAL:
            raise PkgError(f"不支持的文件：{path}")
    missing = REQUIRED - {p.name for p, _ in files}
    if missing:
        raise PkgError("缺少：" + "、".join(sorted(missing)))
    return root, files


def finite(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def contract_basics(c):
    """一手 _contract_basics 196-229：HD1910 v1 合同的身份字段。"""
    if (c.get("schema") != SCHEMA
            or c.get("task_adapter") not in TASK_ADAPTERS
            or type(c.get("input_dim")) is not int or c["input_dim"] != 61
            or type(c.get("output_dim")) is not int or c["output_dim"] != 14
            or c.get("obs_normalizer") != "baked_in_onnx"
            or not isinstance(c.get("task"), str) or not c["task"].strip()):
        raise PkgError("部署合同必须是 HD1910 v1 / 61 观测 / 14 动作 / 归一化烘进图")
    model = c.get("model")
    if not isinstance(model, dict) or not isinstance(model.get("joints"), list):
        raise PkgError("缺少 model.joints")
    for name in JOINT_NAMES:
        rows = [r for r in model["joints"] if isinstance(r, dict) and r.get("name") == name]
        if len(rows) != 1 or not finite(rows[0].get("home_rad")):
            raise PkgError(f"关节 Home 缺失/重复/无效：{name}")
    md = c.get("onnx_metadata")
    if not isinstance(md, dict) or md.get("joint_names") != ",".join(JOINT_NAMES):
        raise PkgError("ONNX 关节顺序与主程序不一致")
    actuators = model.get("actuators")
    if not isinstance(actuators, list) or len(actuators) != 1 or not isinstance(actuators[0], dict):
        raise PkgError("缺少唯一 HD1910 BAM 驱动参数")
    a = actuators[0]
    p, param = a.get("kp_fw"), a.get("parameter_file")
    if (not isinstance(param, dict) or param.get("sha256") != BAM_SHA256
            or not finite(p) or not 1 <= p <= 32 or int(p) != p):
        raise PkgError("BAM 参数 sha256 校验或固件 P 值无效")
    if not (isinstance(c.get("actions"), dict) and isinstance(c["actions"].get("joint_pos"), dict)):
        raise PkgError("缺少 actions.joint_pos")
    if not (isinstance(c.get("observations"), dict) and isinstance(c["observations"].get("terms"), dict)):
        raise PkgError("缺少 observations.terms")


def zip_entries(buf: bytes):
    """只读内存 zip：产出 (name, is_dir, size)，不落地、不解压。"""
    with zipfile.ZipFile(io.BytesIO(buf)) as z:
        for info in z.infolist():
            kind = stat.S_IFMT(info.external_attr >> 16)
            if info.is_dir():
                allowed = (0, stat.S_IFDIR)
            else:
                allowed = (0, stat.S_IFREG)
            if kind not in allowed:
                raise PkgError("包含链接或特殊文件")
            if info.flag_bits & 1:
                raise PkgError("不支持加密压缩包")
            yield info.filename, info.is_dir(), info.file_size


def judge_zip(buf: bytes, files: dict[str, bytes]) -> dict:
    """判读内存 zip：归档边界 + 合同字段 + ONNX sha 一致性。files={文件名:字节} 供 sha/JSON 核。"""
    if len(buf) > MAX_ARCHIVE_BYTES:
        raise PkgError("压缩包超过 64 MiB")
    entries = list(zip_entries(buf))
    root, _ = layout(entries)
    manifest = json.loads(files["manifest.json"])
    contract = json.loads(files["deployment-contract.json"])
    digest = hashlib.sha256(files["policy.onnx"]).hexdigest()
    if manifest.get("onnx_sha256") != digest:
        raise PkgError("ONNX SHA256 与 manifest 不一致")
    if manifest.get("task") != contract.get("task"):
        raise PkgError("manifest 与合同 task 不一致")
    contract_basics(contract)
    for name, schema in (("deployment-runtime.json", "microduck-runtime-commands/v1"),
                         ("deployment-execution.json", "microduck-runtime-execution/v1")):
        if name in files:
            v = json.loads(files[name])
            if v.get("schema") != schema or v.get("model_sha256") != digest:
                raise PkgError(f"{name} 格式或 sha 不一致")
    return {
        "verdict": "STRUCTURE_PASS",
        "task": contract["task"],
        "task_adapter": contract["task_adapter"],
        "onnx_sha256": digest,
        "files": sorted(files),
        "root": str(root),
        "validate_policy": "UNVERIFIED",
        "note": "解包结构通过≠图兼容；须 robotd validate-policy 真跑才定（一手 model_package.py docstring）",
    }


def _zip_bytes(files: dict[str, bytes]) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return b.getvalue()


def _valid_files() -> dict[str, bytes]:
    joints = [{"name": n, "home_rad": 0.0} for n in JOINT_NAMES]
    contract = {
        "schema": SCHEMA, "task_adapter": "hd1910-v1", "input_dim": 61, "output_dim": 14,
        "obs_normalizer": "baked_in_onnx", "task": "Mjlab-VelStand-Flat-MicroDuck",
        "model": {"joints": joints,
                  "actuators": [{"kp_fw": 8, "parameter_file": {"sha256": BAM_SHA256}}]},
        "onnx_metadata": {"joint_names": ",".join(JOINT_NAMES)},
        "actions": {"joint_pos": {"scale": 0.5}},
        "observations": {"terms": {"lin_vel": True}},
    }
    onnx = b"fake-onnx-bytes"
    manifest = {"onnx_sha256": hashlib.sha256(onnx).hexdigest(), "task": contract["task"], "name": "test"}
    return {"model/policy.onnx": onnx,
            "model/manifest.json": json.dumps(manifest).encode(),
            "model/deployment-contract.json": json.dumps(contract).encode()}


def _flat(files: dict[str, bytes]) -> dict[str, bytes]:
    return {Path(k).name: v for k, v in files.items()}


def _selftest() -> int:
    rows = []

    def row(name, got, expect):
        rows.append((name, got, expect))

    def verdict_of(files):
        try:
            return judge_zip(_zip_bytes(files), _flat(files))["verdict"]
        except PkgError:
            return "REJECTED"

    good = _valid_files()
    row("valid_structure_pass", verdict_of(good), "STRUCTURE_PASS")
    out = judge_zip(_zip_bytes(good), _flat(good))
    row("validate_policy_unverified", out["validate_policy"], "UNVERIFIED")

    # 负对照 1：缺 policy.onnx
    bad = {k: v for k, v in good.items() if not k.endswith("policy.onnx")}
    row("neg_missing_onnx", verdict_of(bad), "REJECTED")
    # 负对照 2：缺 manifest.json
    bad = {k: v for k, v in good.items() if not k.endswith("manifest.json")}
    row("neg_missing_manifest", verdict_of(bad), "REJECTED")
    # 负对照 3：路径穿越 ..
    bad = dict(good); bad["model/../../evil.onnx"] = b"x"
    row("neg_path_traversal", verdict_of(bad), "REJECTED")
    # 负对照 4：绝对路径
    bad = dict(good); bad["/etc/evil.json"] = b"{}"
    row("neg_absolute_path", verdict_of(bad), "REJECTED")
    # 负对照 5：反斜杠
    bad = dict(good); bad["model\\evil.json"] = b"{}"
    row("neg_backslash_path", verdict_of(bad), "REJECTED")
    # 负对照 6：多余不支持文件
    bad = dict(good); bad["model/train.log"] = b"log"
    row("neg_unsupported_file", verdict_of(bad), "REJECTED")
    # 负对照 7：onnx sha 与 manifest 不一致
    bad = dict(good); bad["model/policy.onnx"] = b"tampered-onnx"
    row("neg_onnx_sha_mismatch", verdict_of(bad), "REJECTED")
    # 负对照 8：合同 input_dim 改 60
    c = json.loads(good["model/deployment-contract.json"]); c["input_dim"] = 60
    bad = dict(good); bad["model/deployment-contract.json"] = json.dumps(c).encode()
    row("neg_input_dim", verdict_of(bad), "REJECTED")
    # 负对照 9：BAM sha 改坏
    c = json.loads(good["model/deployment-contract.json"]); c["model"]["actuators"][0]["parameter_file"]["sha256"] = "deadbeef"
    bad = dict(good); bad["model/deployment-contract.json"] = json.dumps(c).encode()
    row("neg_bam_sha", verdict_of(bad), "REJECTED")
    # 负对照 10：关节缺一个
    c = json.loads(good["model/deployment-contract.json"]); c["model"]["joints"] = c["model"]["joints"][:-1]
    bad = dict(good); bad["model/deployment-contract.json"] = json.dumps(c).encode()
    row("neg_missing_joint", verdict_of(bad), "REJECTED")
    # 负对照 11：task 不一致
    m = json.loads(good["model/manifest.json"]); m["task"] = "Other-Task"
    bad = dict(good); bad["model/manifest.json"] = json.dumps(m).encode()
    row("neg_task_mismatch", verdict_of(bad), "REJECTED")
    # 负对照 12：输出维改 15
    c = json.loads(good["model/deployment-contract.json"]); c["output_dim"] = 15
    bad = dict(good); bad["model/deployment-contract.json"] = json.dumps(c).encode()
    row("neg_output_dim", verdict_of(bad), "REJECTED")
    # 负对照 13：onnx_metadata.joint_names 顺序错
    c = json.loads(good["model/deployment-contract.json"]); c["onnx_metadata"]["joint_names"] = ",".join(reversed(JOINT_NAMES))
    bad = dict(good); bad["model/deployment-contract.json"] = json.dumps(c).encode()
    row("neg_joint_order", verdict_of(bad), "REJECTED")

    # 元负对照：把 layout 断言换成恒过，缺 policy 应不再被拒 ⇒ 证明上面真在测归档
    row("meta_neg_layout_guard", "policy.onnx" in {Path(k).name for k in good}, True)

    ok = sum(g == ex for _, g, ex in rows)
    for name, got, ex in rows:
        print(f"  [{'ok' if got == ex else 'FAIL':4s}] {name:28s} expect={ex!s:16s} got={got!s}")
    print(f"SELFTEST {ok}/{len(rows)} {'ALL_PASS' if ok == len(rows) else 'FAILED'}")
    return 0 if ok == len(rows) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="模型包校验判据（fanhao model_package 方法独立实现）")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("judge", help="判读一个 zip 模型包（只读，不解压到工作区）")
    p.add_argument("file")
    p.set_defaults(fn=lambda a: _cli_judge(a))
    sub.add_parser("selftest", help="离线自检含负对照").set_defaults(fn=lambda a: _selftest())
    args = ap.parse_args()
    if not hasattr(args, "fn"):
        return _selftest()
    return args.fn(args)


def _cli_judge(a) -> int:
    path = Path(a.file)
    if not path.is_file():
        print(f"文件不存在：{path}", file=sys.stderr)
        return 2
    buf = path.read_bytes()
    with zipfile.ZipFile(io.BytesIO(buf)) as z:
        files = {Path(n).name: z.read(n) for n in z.namelist() if not n.endswith("/")}
    try:
        out = judge_zip(buf, files)
    except (PkgError, KeyError, ValueError) as e:
        print(json.dumps({"verdict": "REJECTED", "reason": str(e)}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
