#!/usr/bin/env python3
"""为任意 61/14 MicroDuck ONNX 生成 daemon 可加载的自洽策略目录。

一手依据（.upstream/control48-source-20261202）：
  duck-control/src/deployment.rs:147-159
    directory = path.parent()
    contract_path = directory.join("deployment-contract.json")
    manifest = read_json(directory.join("manifest.json"))
    digest = Sha256(onnx bytes)
    if manifest["onnx_sha256"] != digest || manifest["task"] != json["task"]:
        return "model checksum or task differs from export manifest"

因此本工具只做三件事：计算 onnx sha256、读取契约的 task、生成 manifest.json，
并把 onnx / contract / manifest 放进同一个输出目录。绝不修改 onnx 或契约正文。

用法：
  python md_make_policy_bundle.py --selfcheck
  python md_make_policy_bundle.py \
      --onnx /opt/robot/policies/releases/seed-v5/alpha_stand.onnx \
      --contract /home/radxa/stand-deployment-contract.json \
      --out-dir /opt/robot/policies/local/alpha-stand-bundle \
      --name alpha_stand
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile

EXPECTED_SCHEMA = "microduck-deployment-contract/v1"
EXPECTED_OBS = 61
EXPECTED_ACTION = 14


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def make_bundle(onnx, contract, out_dir, name):
    digest = sha256_file(onnx)
    d = read_json(contract)
    if d.get("schema") != EXPECTED_SCHEMA:
        raise RuntimeError("CONTRACT_SCHEMA_BAD: %r" % d.get("schema"))
    if d.get("input_dim") != EXPECTED_OBS or d.get("output_dim") != EXPECTED_ACTION:
        raise RuntimeError("CONTRACT_DIM_BAD: %s/%s" %
                           (d.get("input_dim"), d.get("output_dim")))
    task = d.get("task")
    if not isinstance(task, str) or not task:
        raise RuntimeError("CONTRACT_TASK_MISSING")

    os.makedirs(out_dir, exist_ok=True)
    shutil.copyfile(onnx, os.path.join(out_dir, "policy.onnx"))
    shutil.copyfile(contract, os.path.join(out_dir, "deployment-contract.json"))
    manifest = {
        "schema_version": 2,
        "model_api": 1,
        "onnx_sha256": digest,
        "task": task,
        "name": name,
        "obs_len": EXPECTED_OBS,
        "action_len": EXPECTED_ACTION,
        "robot": {"model": "microduck", "servos": "xl330", "control_hz": 50},
    }
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")
    return {"mode": "BUILT", "verdict": "BUNDLE_OK", "sha256": digest,
            "task": task, "out_dir": out_dir,
            "policy": os.path.join(out_dir, "policy.onnx")}


def verify_bundle(out_dir):
    """复现 daemon 的两条判据，缺一即红。"""
    onnx = os.path.join(out_dir, "policy.onnx")
    manifest_path = os.path.join(out_dir, "manifest.json")
    contract_path = os.path.join(out_dir, "deployment-contract.json")
    if not all(os.path.isfile(p) for p in (onnx, manifest_path, contract_path)):
        return False
    m = read_json(manifest_path)
    c = read_json(contract_path)
    return (m.get("onnx_sha256") == sha256_file(onnx) and
            m.get("task") == c.get("task"))


def selfcheck():
    checks = []

    def ck(name, cond):
        checks.append((name, bool(cond)))

    with tempfile.TemporaryDirectory() as td:
        onnx = os.path.join(td, "alpha_stand.onnx")
        contract = os.path.join(td, "contract.json")
        out = os.path.join(td, "bundle")
        with open(onnx, "wb") as fh:
            fh.write(b"fake-onnx-bytes-" + os.urandom(32))
        with open(contract, "w", encoding="utf-8") as fh:
            json.dump({"schema": EXPECTED_SCHEMA, "task": "Mjlab-StandUp-Rough-Backlash-MicroDuck",
                       "input_dim": 61, "output_dim": 14}, fh)

        rep = make_bundle(onnx, contract, out, "alpha_stand")
        ck("bundle_ok", rep["verdict"] == "BUNDLE_OK")
        ck("verify_green", verify_bundle(out))

        # 负对照 1：manifest.sha 改坏，必须红
        m = read_json(os.path.join(out, "manifest.json"))
        m["onnx_sha256"] = "0" * 64
        with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8") as fh:
            json.dump(m, fh)
        ck("neg_bad_sha_red", not verify_bundle(out))
        m["onnx_sha256"] = rep["sha256"]
        with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8") as fh:
            json.dump(m, fh)
        ck("restored_green", verify_bundle(out))

        # 负对照 2：契约 task 改坏，必须红
        c = read_json(os.path.join(out, "deployment-contract.json"))
        c["task"] = "Wrong-Task"
        with open(os.path.join(out, "deployment-contract.json"), "w", encoding="utf-8") as fh:
            json.dump(c, fh)
        ck("neg_bad_task_red", not verify_bundle(out))
        c["task"] = "Mjlab-StandUp-Rough-Backlash-MicroDuck"
        with open(os.path.join(out, "deployment-contract.json"), "w", encoding="utf-8") as fh:
            json.dump(c, fh)
        ck("restored_again_green", verify_bundle(out))

        # 负对照 3：契约维度不符，生成必须拒绝
        with open(contract, "w", encoding="utf-8") as fh:
            json.dump({"schema": EXPECTED_SCHEMA, "task": "T",
                       "input_dim": 51, "output_dim": 14}, fh)
        try:
            make_bundle(onnx, contract, out, "bad")
            rejected = False
        except RuntimeError:
            rejected = True
        ck("neg_bad_dim_rejected", rejected)

        # 负对照 4：缺 policy.onnx，验证必须红
        os.remove(os.path.join(out, "policy.onnx"))
        ck("neg_missing_onnx_red", not verify_bundle(out))

    ok = all(p for _, p in checks)
    for name, passed in checks:
        print("  [%s] %s" % ("PASS" if passed else "FAIL", name))
    print("SELFCHECK %d/%d %s" % (sum(1 for _, p in checks if p), len(checks),
                                  "ALL_PASS" if ok else "FAILED"))
    return 0 if ok else 2


def main(argv):
    if "--selfcheck" in argv:
        return selfcheck()
    ap = argparse.ArgumentParser()
    ap.add_argument("--onnx", required=True)
    ap.add_argument("--contract", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--name", default="alpha_stand")
    ap.add_argument("--verify-only", action="store_true")
    a = ap.parse_args(argv)
    if a.verify_only:
        ok = verify_bundle(a.out_dir)
        print(json.dumps({"mode": "VERIFY", "verdict": "BUNDLE_OK" if ok else "BUNDLE_BAD",
                          "out_dir": a.out_dir}, ensure_ascii=False, indent=2))
        return 0 if ok else 3
    rep = make_bundle(a.onnx, a.contract, a.out_dir, a.name)
    rep["verified"] = verify_bundle(a.out_dir)
    if not rep["verified"]:
        rep["verdict"] = "FAIL"
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["verified"] else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
