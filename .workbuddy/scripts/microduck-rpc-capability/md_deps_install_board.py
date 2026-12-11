#!/usr/bin/env python3
"""板侧通用工具：免 apt / 免 ensurepip，用 pip.pyz 单文件在隔离目录装 Python 依赖。

适用场景：板子无 pip、venv 缺 ensurepip（Debian python3.x-venv 未装），但能 curl。
- pip.pyz 是 PyPA 官方单文件分发；curl 下来后 `python3 pip.pyz install --target DIR`。
- 全程在 --workdir（默认 /tmp/md-deps），不动系统 python，可删回滚。
- 默认清华镜像（官方 pypi 在国内极慢，实测 8s 仅 34KB/49MB；清华 16MB/s）。

参数（经 runner --args 传入）：
  --mirror URL      pip index-url（默认清华）
  --workdir DIR     隔离工作目录（默认 /tmp/md-deps）
  --pkgs "a b c"    包名空格分隔（默认 numpy Pillow zxing-cpp）
  --imports "a b c"import 验证模块名（默认 numpy PIL zxingcpp）
  --cleanup         删除工作目录并退出

输出一行 JSON；verdict=ALL_DEPS_READY 仅当所有 import 验证通过。
"""
import argparse
import json
import os
import subprocess
import sys


def run(cmd, timeout=420):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": (p.stdout or "").strip()[-500:],
                "err": (p.stderr or "").strip()[-500:]}
    except subprocess.TimeoutExpired:
        return {"rc": -999, "out": "TIMEOUT", "err": "exceeded %ss" % timeout}
    except Exception as e:
        return {"rc": -998, "out": "", "err": "%s:%s" % (type(e).__name__, str(e)[:120])}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mirror", default="https://pypi.tuna.tsinghua.edu.cn/simple")
    ap.add_argument("--workdir", default="/tmp/md-deps")
    ap.add_argument("--pkgs", default="numpy Pillow zxing-cpp")
    ap.add_argument("--imports", default="numpy PIL zxingcpp")
    ap.add_argument("--cleanup", action="store_true")
    args = ap.parse_args()

    wd = args.workdir
    pyz = wd + "/pip.pyz"
    target = wd + "/libs"
    facts = {"provenance": "DEPS_INSTALL_ISOLATED", "workdir": wd,
             "target": target, "mirror": args.mirror}

    if args.cleanup:
        facts["cleanup"] = run("rm -rf %s" % wd, timeout=30)
        print(json.dumps(facts, ensure_ascii=False, sort_keys=True))
        return

    run("mkdir -p %s" % wd, timeout=15)
    facts["pip_pyz_download"] = run(
        "curl -sS -L -m 60 -o %s https://bootstrap.pypa.io/pip/pip.pyz && ls -la %s | tail -1" % (pyz, pyz),
        timeout=75)
    if not os.path.exists(pyz) or os.path.getsize(pyz) < 100000:
        facts["verdict"] = "PYZ_DOWNLOAD_FAILED"
        print(json.dumps(facts, ensure_ascii=False, sort_keys=True))
        return

    facts["pip_pyz_version"] = run("python3 %s --version" % pyz, timeout=30)
    facts["install"] = run(
        "python3 %s install --disable-pip-version-check --index-url %s --target %s %s" %
        (pyz, args.mirror, target, args.pkgs), timeout=420)

    verify = {}
    for mod in args.imports.split():
        r = run("PYTHONPATH=%s python3 -c 'import %s; print(\"OK\")'" % (target, mod), timeout=30)
        verify[mod] = "OK" if r["rc"] == 0 and "OK" in r["out"] else "FAIL:%s" % r["err"][-120:]
    facts["import_verify"] = verify
    facts["verdict"] = "ALL_DEPS_READY" if verify and all(v == "OK" for v in verify.values()) else "PARTIAL_OR_FAILED"
    facts["rollback"] = "rm -rf %s" % wd
    facts["note"] = "隔离目录装包，未动系统 python；PYTHONPATH 指向 target 即可用"
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
