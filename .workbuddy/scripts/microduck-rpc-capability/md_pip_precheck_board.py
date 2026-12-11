#!/usr/bin/env python3
"""板侧只读预检：判断扫码依赖(zxingcpp/numpy/PIL)能否安装。

不安装任何东西，只查：python/pip 版本、依赖是否已装、pip 源连通、磁盘空间。
输出一行 JSON。
"""
import importlib.util
import json
import shutil
import subprocess


def run(cmd, timeout=12):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": (p.stdout or "").strip()[:400],
                "err": (p.stderr or "").strip()[:200]}
    except subprocess.TimeoutExpired:
        return {"rc": -999, "out": "TIMEOUT", "err": "exceeded %ss" % timeout}
    except Exception as e:
        return {"rc": -998, "out": "", "err": "%s:%s" % (type(e).__name__, str(e)[:120])}


def main():
    mods = {}
    for m in ("numpy", "PIL", "zxingcpp"):
        try:
            mods[m] = "PRESENT" if importlib.util.find_spec(m) else "MISSING"
        except Exception as e:
            mods[m] = "ERROR:%s" % type(e).__name__

    facts = {
        "provenance": "PIP_PRECHECK_READONLY",
        "python3": run("python3 --version"),
        "pip3": run("python3 -m pip --version"),
        "modules": mods,
        # pip 源连通性：只抓索引首页，不下载包
        "pypi_reach": run("curl -sS -m 8 -o /dev/null -w '%{http_code}' https://pypi.org/simple/ 2>&1"),
        "disk_root": run("df -h / | tail -1"),
        "venv_available": run("python3 -m venv --help >/dev/null 2>&1 && echo YES || echo NO"),
        "note": "只读预检；未安装任何包、未改系统 python",
    }
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
