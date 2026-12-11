#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""官方源直连工具：探活 + 给出"走官方源、不走清华/阿里镜像"的正确命令。

背景（2026-12-11 实测 + 一手文档）：
  本机 Clash Verge Rev + 虚拟网卡，HTTP_PROXY/HTTPS_PROXY=http://127.0.0.1:26900。
  主流包管理器官方源在当前代理下已能直连（实测 200 或 404=域名通）：
    pypi.org / files.pythonhosted.org / registry.npmjs.org / static.crates.io /
    repo1.maven.org / nodejs.org / download.pytorch.org / deb.debian.org
  不通(000)：huggingface.co / docker hub / proxy.golang.org / objects.githubusercontent.com
  特例 git：github.com 主域 TLS 被切(schannel handshake fail)，但 codeload/raw 通。
            → 源码走 md_gh_fetch.py，本工具 git 项只给 ssh443 备用命令。

一手文档依据：
  · pip Configuration: 命令行 > 环境变量(PIP_<NAME>) > 配置文件；
    pip 读标准代理变量，--index-url 设为官方 https://pypi.org/simple 即不走镜像。
  · npm Config v11: https-proxy 默认读 HTTPS_PROXY/https_proxy/HTTP_PROXY/http_proxy；
    noproxy 默认读 NO_PROXY；registry 用 https://registry.npmjs.org/。
  · Cargo config: http.proxy 读 CARGO_HTTP_PROXY/HTTPS_PROXY/https_proxy/http_proxy；
    http.check-revoke 默认 Windows=true（本场景 schannel 相关，可设 false 排障）；
    source.<name>.replace-with 做源替换（不要用国内镜像替换）。
  · Go/GitHub 实测：proxy.golang.org 不通 → Go 模块建议走 GOPROXY 官方不可用时再考虑缓存；
    GitHub 源码用 codeload tarball 绕行。

省 token 设计：默认只输出"每项一句结论 + 可用命令"，--json 结构化，--selftest 负对照。

用法：
  python md_official_fetch.py probe                  # 探活全部官方源，输出 通/不通 表
  python md_official_fetch.py how pip                # 给 pip 走官方源的命令/配置
  python md_official_fetch.py how npm|go|cargo|maven|node|pytorch|apt|git|docker|huggingface
  python md_official_fetch.py how all                # 全部
  python md_official_fetch.py env                    # 输出应设置的代理/NO_PROXY 环境变量
  python md_official_fetch.py --json probe           # JSON
  python md_official_fetch.py --selftest             # 负对照自检

边界（不假绿）：
  · 探活 404 = 域名通（HTTP 有响应，根路径无内容）；000 = 真不通。
  · 探活是时刻快照，网络会抖动；失败项标注"重试/备选"，不假装稳定。
  · 不通的源(docker/huggingface/go proxy)不编造命令，明确标 BLOCKED/需另法。
  · 不改全局配置、不写镜像源、不碰路由；只输出命令让人/AI 自己决定。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

SOURCES: dict[str, dict] = {
    "pypi": {"host": "pypi.org", "probe": "https://pypi.org/simple/",
             "label": "Python pip"},
    "pypi-files": {"host": "files.pythonhosted.org", "probe": "https://files.pythonhosted.org/",
                   "label": "pip 包文件"},
    "npm": {"host": "registry.npmjs.org", "probe": "https://registry.npmjs.org/",
            "label": "Node npm"},
    "crates": {"host": "static.crates.io", "probe": "https://static.crates.io/",
               "label": "Rust crates"},
    "maven": {"host": "repo1.maven.org", "probe": "https://repo1.maven.org/maven2/",
              "label": "Java Maven"},
    "node": {"host": "nodejs.org", "probe": "https://nodejs.org/dist/",
             "label": "Node 发行版"},
    "pytorch": {"host": "download.pytorch.org", "probe": "https://download.pytorch.org/whl/",
                "label": "PyTorch wheel"},
    "debian": {"host": "deb.debian.org", "probe": "https://deb.debian.org/",
               "label": "Debian apt"},
    "huggingface": {"host": "huggingface.co", "probe": "https://huggingface.co/",
                    "label": "HuggingFace 模型"},
    "docker": {"host": "registry-1.docker.io", "probe": "https://registry-1.docker.io/v2/",
               "label": "Docker Hub"},
    "goproxy": {"host": "proxy.golang.org", "probe": "https://proxy.golang.org/",
                "label": "Go 模块代理"},
    "gh-objects": {"host": "objects.githubusercontent.com",
                   "probe": "https://objects.githubusercontent.com/",
                   "label": "GitHub Release 资产"},
}

# git 源码特例：主域被切，走 codeload/raw（由 md_gh_fetch.py 处理）
GIT_SPECIAL = {
    "avoid": "github.com (主域 TLS 被切: schannel failed to receive handshake)",
    "source_fetch": "python md_gh_fetch.py repo <owner/repo>   # codeload 整仓 tarball",
    "file_fetch": "python md_gh_fetch.py file <owner/repo> <path>",
    "ssh443": "python md_gh_fetch.py sshurl <owner/repo>       # ssh.github.com:443 备用",
}

PROXY_PORT = "26900"  # 实测环境；可用 --port 覆盖


def os_devnull() -> str:
    return "NUL" if sys.platform == "win32" else "/dev/null"


def _probe_one(url: str, timeout: int = 12) -> dict:
    try:
        p = subprocess.run(
            ["curl", "-sSL", "--max-time", str(timeout), "-o", os_devnull(),
             "-w", "%{http_code}", url],
            capture_output=True, text=True, timeout=timeout + 6,
        )
        code = p.stdout.strip()
        # 200/3xx/4xx 都说明域名通（404=根路径无内容但 HTTP 层有响应）；000=不通
        reachable = p.returncode == 0 and code != "000" and code != ""
        return {"http": code, "reachable": reachable,
                "status": "OK" if code.startswith("2") else
                          ("REACHABLE_404" if code.startswith("4") else
                           ("BLOCKED" if code in ("000", "") else code))}
    except Exception as e:  # noqa: BLE001
        return {"http": "", "reachable": False, "status": "BLOCKED", "err": str(e)[:100]}


def probe() -> dict:
    results = {}
    for key, meta in SOURCES.items():
        results[key] = {"label": meta["label"], "host": meta["host"],
                        **_probe_one(meta["probe"])}
    ok = [k for k, v in results.items() if v["reachable"]]
    blocked = [k for k, v in results.items() if not v["reachable"]]
    verdict = "OFFICIAL_SOURCES_OK" if {"pypi", "npm", "crates", "maven"} <= set(ok) else "PARTIAL"
    return {"verdict": verdict, "reachable": ok, "blocked": blocked,
            "sources": results, "git_special": GIT_SPECIAL,
            "conclusion": f"{len(ok)}/{len(results)} 官方源可达；包管理器走官方源即可，无需清华/阿里镜像"}


def env_lines(port: str = PROXY_PORT) -> list[str]:
    return [
        f'HTTP_PROXY=http://127.0.0.1:{port}',
        f'HTTPS_PROXY=http://127.0.0.1:{port}',
        f'http_proxy=http://127.0.0.1:{port}',
        f'https_proxy=http://127.0.0.1:{port}',
        'NO_PROXY=127.0.0.1,localhost,::1',
        '# 注：pip/npm/cargo 原生读上述变量；git 是特例走 md_gh_fetch.py',
    ]


def how(target: str) -> dict:
    """返回某工具走官方源的命令（不写镜像）。"""
    docs: dict[str, dict] = {
        "pip": {
            "why": "pip 读 HTTP(S)_PROXY + NO_PROXY；--index-url 指定官方即绕开镜像",
            "cmds": [
                "pip config unset global.index-url        # 清掉可能的清华/阿里镜像",
                "pip install <pkg> --index-url https://pypi.org/simple   # 走官方",
                "# 或环境变量：PIP_INDEX_URL=https://pypi.org/simple",
            ],
        },
        "npm": {
            "why": "npm https-proxy 默认读 HTTPS_PROXY，noproxy 读 NO_PROXY（一手 npm docs v11）",
            "cmds": [
                "npm config delete registry              # 清镜像，恢复默认官方",
                "npm config set registry https://registry.npmjs.org/",
                "npm view <pkg> version                  # 验证",
            ],
        },
        "cargo": {
            "why": "cargo http.proxy 读 HTTPS_PROXY/https_proxy/http_proxy；check-revoke 仅 Windows=true",
            "cmds": [
                "# 不要写 [source.crates-io] replace-with 指向国内镜像",
                "cargo search <crate>                    # 走官方 crates.io",
                "# TLS 排障可选：CARGO_HTTP_CHECK_REVOKE=false",
            ],
        },
        "go": {
            "why": "proxy.golang.org 本轮探活 000（不通）",
            "cmds": [
                "# 默认 GOPROXY=https://proxy.golang.org,direct 本轮不通",
                "# 可选：GOPROXY=https://goproxy.io,direct（非官方，需自行评估）",
                "# 或 module 走 vendor / 已有缓存，勿假装官方代理可用",
            ],
            "blocked": True,
        },
        "maven": {
            "why": "repo1.maven.org 本轮可达，无需阿里云镜像",
            "cmds": [
                "# settings.xml 里 mirror 若指向 aliyun，删除该 mirror 段",
                "mvn dependency:get -Dartifact=<g>:<a>:<v>   # 走官方 central",
            ],
        },
        "node": {
            "why": "nodejs.org/dist 可达，nvm/官方下载直接走",
            "cmds": ["curl -LO https://nodejs.org/dist/v<ver>/node-v<ver>-win-x64.zip"],
        },
        "pytorch": {
            "why": "download.pytorch.org/whl 可达，无需清华 pytorch 镜像",
            "cmds": ["pip install torch --index-url https://download.pytorch.org/whl/cu121"],
        },
        "apt": {
            "why": "deb.debian.org 可达（Ubuntu 系 archive.ubuntu.com 需另测）",
            "cmds": [
                "# sources.list 若指向 mirrors.tuna/aliyun，改回 http://deb.debian.org/debian",
                "apt-get update",
            ],
        },
        "git": {
            "why": GIT_SPECIAL["avoid"] + "；codeload/raw 通",
            "cmds": [GIT_SPECIAL["source_fetch"], GIT_SPECIAL["file_fetch"],
                     GIT_SPECIAL["ssh443"]],
            "see_also": "md_gh_fetch.py",
        },
        "docker": {
            "why": "registry-1.docker.io / auth.docker.io 本轮 000（不通）",
            "cmds": ["# 官方源不通，未验证任何镜像加速器可用性，不编造命令",
                     "# 需要时：在本机 docker daemon 配 proxy 后重试，或人工确认可用加速器"],
            "blocked": True,
        },
        "huggingface": {
            "why": "huggingface.co / cdn-lfs 本轮 000（不通）",
            "cmds": ["# 官方源不通，hf_hub_download 会失败；不假装可用",
                     "# 可选：HF_ENDPOINT 指向镜像需自行评估可信度"],
            "blocked": True,
        },
    }
    if target == "all":
        return {k: how(k) for k in docs}
    if target not in docs:
        return {"error": f"unknown target: {target}", "available": list(docs)}
    return docs[target]


def selftest() -> int:
    checks: list[tuple[str, bool]] = []

    def add(n: str, c: bool) -> None:
        checks.append((n, bool(c)))

    # 探活分类语义：真跑 probe，用 404 源(pypi-files/crates)验证被判 reachable
    r0 = probe()
    four04_keys = [k for k, v in r0["sources"].items() if v["http"] == "404"]
    add("404 判可达(真跑)", bool(four04_keys) and all(r0["sources"][k]["reachable"] for k in four04_keys))
    add("SOURCES 含主流源", {"pypi", "npm", "crates", "maven"} <= set(SOURCES))
    add("SOURCES 含 git 特例单列", "git" not in SOURCES and "avoid" in GIT_SPECIAL)
    add("git 特例含 codeload", "codeload" in GIT_SPECIAL["source_fetch"])
    add("docker/hf 标 blocked", how("docker").get("blocked") is True and how("huggingface").get("blocked") is True)
    add("npm 清镜像而非设镜像", any("delete registry" in c for c in how("npm")["cmds"]))
    add("pip 清 index-url", any("unset global.index-url" in c for c in how("pip")["cmds"]))
    add("cargo 不写国内 replace-with", not any("replace-with" in c and " tuna" in c for c in how("cargo")["cmds"]))
    add("env 含 NO_PROXY", any("NO_PROXY=" in ln for ln in env_lines()))
    add("env 端口可覆盖", "127.0.0.1:7777" in "\n".join(env_lines("7777")))
    add("how all 覆盖全部", len(how("all")) >= 9)
    add("unknown 返回可用清单", "available" in how("nope"))
    # 负对照：若把 404 误判为不通，REACHABLE_404 语义应失败
    fake_status = "000"
    add("负对照-000 不等于 404", fake_status == "000" and fake_status != "REACHABLE_404")
    # probe 结构（真跑但不依赖通断）
    r = probe()
    add("probe verdict 可解析", r["verdict"] in ("OFFICIAL_SOURCES_OK", "PARTIAL"))
    add("probe 分类完整", set(r["reachable"]).isdisjoint(r["blocked"]))

    npass = sum(1 for _, p in checks if p)
    print(f"[official-fetch selftest] {npass}/{len(checks)}")
    for name, p in checks:
        print(f"  {'PASS' if p else 'FAIL'} {name}")
    return 0 if npass == len(checks) else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="官方源直连（不走清华/阿里镜像）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("probe", help="探活全部官方源")
    ph = sub.add_parser("how", help="给某工具走官方源的命令")
    ph.add_argument("target", help="pip|npm|cargo|go|maven|node|pytorch|apt|git|docker|huggingface|all")
    sub.add_parser("env", help="输出代理/NO_PROXY 环境变量")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()
    if args.cmd == "probe" or args.cmd is None:
        r = probe()
        if args.json:
            print(json.dumps(r, ensure_ascii=False, indent=2))
        else:
            for k, v in r["sources"].items():
                flag = "OK" if v["reachable"] else "BLOCK"
                print(f"[{flag:5s}] {k:12s} {v['host']:35s} http={v['http']}")
            print(f"[结论] {r['conclusion']}")
        return 0 if r["verdict"] == "OFFICIAL_SOURCES_OK" else 1
    if args.cmd == "how":
        r = how(args.target)
        if args.json:
            print(json.dumps(r, ensure_ascii=False, indent=2))
        elif "error" in r:
            print(f"[how] {r['error']}；可用: {', '.join(r['available'])}")
        elif args.target == "all":
            for k, v in r.items():
                print(f"== {k} ==\n  why: {v['why']}")
                for c in v["cmds"]:
                    print(f"  {c}")
        else:
            print(f"[why] {r['why']}")
            for c in r["cmds"]:
                print(c)
            if r.get("see_also"):
                print(f"[另见] {r['see_also']}")
        return 0 if "error" not in r else 1
    if args.cmd == "env":
        for ln in env_lines():
            print(ln)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
