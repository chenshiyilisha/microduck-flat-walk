#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GitHub 资料获取工具：绕开 github.com 主域 TLS 被切，走实测可通的 codeload/raw 域名。

一手实测（2026-12-11，本机 Clash Verge Rev + 虚拟网卡环境）：
  · git clone / git ls-remote https://github.com/... → schannel: failed to receive handshake
    (切 openssl 后端也挂: unexpected eof while reading; socks5h 7897 同样挂)
    根因 = github.com 主域 TLS 握手被针对性干扰；代理 CONNECT 隧道本身建立成功(200)、
    ALPN 协商成功，卡在 TLS renegotiating —— 不是"代理不稳定"，是主域被切。
  · codeload.github.com/<owner>/<repo>/tar.gz/refs/heads/<branch> → 200
    (实测 540MB / 1405 文件 110s 下完；断点续传 -C - 可用)  ← 整仓源码走这里
  · raw.githubusercontent.com/<...>/<file> → 200 (0.37s)       ← 单文件走这里
  · ssh.github.com:443 → TCP OPEN                              ← git over SSH 备用
  · api.github.com/contents → 403 (未认证 60/h 配额耗尽)        ← 需 token，非首选

为什么要这个工具：用户规矩「分析 GitHub 仓库先完整拉到本地再挖，不要逐文件 WebFetch」。
但 git clone 主域不通，曾卡住多轮。本工具把"能通的域名"固化，AI 一句话拉全仓。

用法（省 token：默认只输出关键行 + 一句结论，--json 结构化）：
  python md_gh_fetch.py probe                          # 探活 4 入口，给可用结论
  python md_gh_fetch.py repo  hshi74/toddlerbot        # 整仓 tarball 断点续传到 .upstream/
  python md_gh_fetch.py file  owner/repo path/to/file  # 单文件(需 --branch)
  python md_gh_fetch.py sshurl owner/repo              # 输出 ssh.github.com:443 备用 clone 命令
  python md_gh_fetch.py --json probe                   # JSON 输出供上层判定
  python md_gh_fetch.py --selftest                     # 负对照自检(URL 构造/域名选择/边界)

边界（不假绿）：
  · 只解决"把仓库源码拿到本地"，不解决 git push/写操作（写走 github.com 主域仍可能被切）。
  · 下载成功 ≠ 源码可信/可编译，仍需本地核验。
  · 不改系统代理、不碰 TUN/路由、不写 mcp.json；纯 curl + 域名选择。
"""
from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[3]
UPSTREAM = ROOT / ".upstream"

# 实测结论：主域被切，这 3 个域名通，api 需 token
REACHABLE = ("codeload.github.com", "raw.githubusercontent.com", "ssh.github.com")
BLOCKED_MAIN = "github.com"
API_HOST = "api.github.com"

PROBE_TARGETS = {
    "codeload": "https://codeload.github.com/octocat/Hello-World/tar.gz/refs/heads/master",
    "raw": "https://raw.githubusercontent.com/octocat/Hello-World/master/README",
    "ssh443": "ssh.github.com:443",
    "api": "https://api.github.com/rate_limit",
}


def _curl_get(url: str, timeout: int = 15) -> dict:
    """返回 {ok, http, err}。只探测，不落盘。"""
    try:
        p = subprocess.run(
            ["curl", "-sSL", "--max-time", str(timeout), "-o", os_devnull(),
             "-w", "%{http_code}", url],
            capture_output=True, text=True, timeout=timeout + 8,
        )
        code = p.stdout.strip()
        return {"ok": p.returncode == 0 and code.startswith("2"),
                "http": code, "err": (p.stderr or "").strip()[:120]}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "http": "", "err": str(e)[:120]}


def os_devnull() -> str:
    return "NUL" if sys.platform == "win32" else "/dev/null"


def probe() -> dict:
    res = {}
    for name, target in PROBE_TARGETS.items():
        if name == "ssh443":
            # TCP 探活：ssh.github.com 是 SSH-over-443，不是 HTTP 服务，不能 curl https
            try:
                with socket.create_connection(("ssh.github.com", 443), timeout=10):
                    res[name] = {"ok": True, "http": "TCP_OPEN", "err": ""}
            except Exception as e:  # noqa: BLE001
                res[name] = {"ok": False, "http": "TCP_FAIL", "err": str(e)[:120]}
        else:
            res[name] = _curl_get(target)
    usable = [k for k in ("codeload", "raw", "ssh443") if res.get(k, {}).get("ok")]
    api_ok = bool(res.get("api", {}).get("ok"))
    # codeload 通 = 能拉全仓，即核心能力具备；raw/ssh 是补充通道
    if "codeload" in usable:
        verdict = "GH_FETCH_OK"
        conclusion = ("codeload 通→整仓可拉" +
                      ("；raw 可抓单文件" if "raw" in usable else "；raw 本轮抖动，单文件可重试或走整仓") +
                      "；别用 git clone github.com 主域")
    elif "ssh443" in usable:
        verdict = "GH_FETCH_SSH_ONLY"
        conclusion = "仅 ssh.github.com:443 通→用 sshurl 命令 clone；codeload/raw 本轮不通"
    else:
        verdict = "GH_FETCH_DEGRADED"
        conclusion = "入口不通，需人工检查网络/代理"
    return {"verdict": verdict, "probes": res, "usable": usable,
            "api": "OK" if api_ok else "RATE_LIMIT_OR_BLOCKED",
            "avoid": BLOCKED_MAIN, "conclusion": conclusion}


def repo_url(owner_repo: str, branch: str = "main") -> str:
    """整仓 tarball URL。只拼域名，不含凭据。"""
    return f"https://codeload.github.com/{owner_repo}/tar.gz/refs/heads/{branch}"


def file_url(owner_repo: str, path: str, branch: str = "main") -> str:
    """单文件 raw URL。"""
    return f"https://raw.githubusercontent.com/{owner_repo}/{branch}/{path.lstrip('/')}"


def ssh_clone_cmd(owner_repo: str) -> str:
    """git over ssh.github.com:443 备用克隆命令（写操作/需历史时用）。"""
    return (f"GIT_SSH_COMMAND='ssh -o HostName=ssh.github.com -o Port=443' "
            f"git clone git@github.com:{owner_repo}.git")


def tarball_usable(tgz: Path) -> bool:
    """完整 gzip tarball 才复用；半截流 / 404 文本必须重下。
    一手教训 2026-12-15：codeload 动态 tarball 实测拒绝 byte ranges
    (curl: 33 HTTP server does not seem to support byte ranges)，
    '-C -' 续传半截包必然卡死，故改成 gzip -t 验真 + 整包重下。
    """
    try:
        if not tgz.exists() or tgz.stat().st_size < 1024:
            return False
        return subprocess.run(["gzip", "-t", str(tgz)],
                              capture_output=True).returncode == 0
    except Exception:  # noqa: BLE001
        return False


def do_repo(owner_repo: str, branch: str = "main", out_dir: Path | None = None) -> dict:
    """整仓 tarball 下载 + 解压到 .upstream/<repo>；完整包复用，残缺包重下。"""
    dest_dir = out_dir or UPSTREAM
    dest_dir.mkdir(parents=True, exist_ok=True)
    repo_name = owner_repo.split("/")[-1]
    tgz = dest_dir / f"_gh_{repo_name}_{branch}.tar.gz"
    url = repo_url(owner_repo, branch)
    if tarball_usable(tgz):
        code = "reuse"
    else:
        tgz.unlink(missing_ok=True)
        try:
            p = subprocess.run(
                ["curl", "-sSL", "--retry", "5", "--retry-all-errors",
                 "--retry-delay", "2", "--max-time", "600", "-o", str(tgz),
                 "-w", "%{http_code}", url],
                capture_output=True, text=True, timeout=630,
            )
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "url": url, "err": str(e)[:160]}
        code = p.stdout.strip()
        if p.returncode != 0 or not code.startswith("2") or not tarball_usable(tgz):
            return {"ok": False, "url": url, "http": code,
                    "err": (p.stderr or "").strip()[:160]}
    # 解压并规范目录名 <repo>-<branch> -> <repo>
    unpack = subprocess.run(["tar", "-xzf", str(tgz), "-C", str(dest_dir)],
                            capture_output=True, text=True)
    if unpack.returncode != 0:
        return {"ok": False, "url": url, "http": code, "stage": "untar",
                "err": (unpack.stderr or "").strip()[:160]}
    extracted = dest_dir / f"{repo_name}-{branch}"
    final = dest_dir / repo_name
    if extracted.exists() and not final.exists():
        extracted.rename(final)
    n_files = sum(1 for _ in final.rglob("*") if _.is_file()) if final.exists() else 0
    return {"ok": True, "url": url, "http": code, "tarball": str(tgz),
            "dir": str(final), "files": n_files,
            "conclusion": f"整仓已落地 {final}（{n_files} 文件）；保留 tarball 便于重解压"}


def do_file(owner_repo: str, path: str, branch: str = "main", out: Path | None = None) -> dict:
    url = file_url(owner_repo, path, branch)
    if out is None:
        print(url)
        return {"ok": True, "url": url, "mode": "url_only"}
    out.parent.mkdir(parents=True, exist_ok=True)
    p = subprocess.run(
        ["curl", "-sSL", "--max-time", "40", "-o", str(out), "-w", "%{http_code}", url],
        capture_output=True, text=True, timeout=55,
    )
    code = p.stdout.strip()
    ok = p.returncode == 0 and code.startswith("2")
    return {"ok": ok, "url": url, "http": code, "file": str(out),
            "bytes": out.stat().st_size if out.exists() else 0}


def selftest() -> int:
    """负对照自检：URL 构造 / 域名选择 / 边界，不依赖网络。"""
    checks: list[tuple[str, bool]] = []

    def add(name: str, cond: bool) -> None:
        checks.append((name, bool(cond)))

    # URL 构造
    add("repo_url 用 codeload 非主域", repo_url("a/b", "main") ==
        "https://codeload.github.com/a/b/tar.gz/refs/heads/main")
    add("repo_url 避开 github.com 主域", urlparse(repo_url("a/b")).hostname != BLOCKED_MAIN)
    add("file_url 用 raw 非主域", file_url("a/b", "x/y.py", "dev") ==
        "https://raw.githubusercontent.com/a/b/dev/x/y.py")
    add("file_url strip 前导斜杠", file_url("a/b", "/x.py") ==
        "https://raw.githubusercontent.com/a/b/main/x.py")
    add("sshurl 走 443 非 22", "Port=443" in ssh_clone_cmd("a/b") and "git@github.com:a/b.git" in ssh_clone_cmd("a/b"))
    # 域名集合边界
    add("REACHABLE 不含被切主域", BLOCKED_MAIN not in REACHABLE)
    add("REACHABLE 含 codeload 与 raw", "codeload.github.com" in REACHABLE and "raw.githubusercontent.com" in REACHABLE)
    add("API_HOST 不在 REACHABLE", API_HOST not in REACHABLE)
    # 负对照：若误把主域当可达，边界判定必失败
    fake = set(REACHABLE) | {BLOCKED_MAIN}
    add("负对照-主域混入可达必失败", BLOCKED_MAIN in fake and BLOCKED_MAIN not in REACHABLE)
    # probe 结构（真跑一次探活但只断言结构，不依赖通断）
    r = probe()
    add("probe verdict 可解析", r["verdict"] in ("GH_FETCH_OK", "GH_FETCH_SSH_ONLY", "GH_FETCH_DEGRADED"))
    add("probe 含 4 入口", set(r["probes"]) == set(PROBE_TARGETS))
    add("probe 给结论字段", "conclusion" in r and "avoid" in r)
    # tarball 验真（脱网，负对照）：残缺/404/截断必拒，完整 gzip 必收
    import gzip as _gz, tempfile as _tf
    with _tf.TemporaryDirectory() as _d:
        _p = Path(_d)
        add("tarball 不存在必拒", not tarball_usable(_p / "none.tar.gz"))
        _e = _p / "404.tar.gz"; _e.write_bytes(b"404: Not Found")
        add("tarball 404文本必拒", not tarball_usable(_e))
        import os as _os
        _blob = _os.urandom(4096)  # 不可压缩，确保 gzip 后仍 >1024 字节阈值
        _t = _p / "trunc.tar.gz"; _t.write_bytes(_gz.compress(_blob)[:600])
        add("tarball 截断gzip必拒", not tarball_usable(_t))
        _g = _p / "good.tar.gz"; _g.write_bytes(_gz.compress(_blob))
        add("tarball 完整gzip必收", tarball_usable(_g))

    npass = sum(1 for _, p in checks if p)
    print(f"[gh-fetch selftest] {npass}/{len(checks)}")
    for name, p in checks:
        print(f"  {'PASS' if p else 'FAIL'} {name}")
    return 0 if npass == len(checks) else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="GitHub 资料获取（绕开主域 TLS 被切）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("probe", help="探活 4 入口")
    pr = sub.add_parser("repo", help="整仓 tarball 下载+解压到 .upstream/")
    pr.add_argument("owner_repo")
    pr.add_argument("--branch", default="main")
    pf = sub.add_parser("file", help="单文件：不给定 out 则只打印 URL")
    pf.add_argument("owner_repo")
    pf.add_argument("path")
    pf.add_argument("--branch", default="main")
    pf.add_argument("--out", default="")
    ps = sub.add_parser("sshurl", help="输出 ssh.github.com:443 备用 clone 命令")
    ps.add_argument("owner_repo")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()

    if args.cmd == "probe" or args.cmd is None:
        r = probe()
        if args.json:
            print(json.dumps(r, ensure_ascii=False, indent=2))
        else:
            for k, v in r["probes"].items():
                print(f"[probe] {k:9s} ok={v['ok']} http={v['http']}")
            print(f"[gh-fetch] {r['verdict']} 可用={r['usable']} api={r['api']}")
            print(f"[结论] {r['conclusion']}")
        return 0 if r["verdict"] in ("GH_FETCH_OK", "GH_FETCH_SSH_ONLY") else 1
    if args.cmd == "repo":
        r = do_repo(args.owner_repo, args.branch)
        if args.json:
            print(json.dumps(r, ensure_ascii=False, indent=2))
        else:
            print(f"[repo] {r.get('conclusion', 'FAIL')}" if r["ok"]
                  else f"[repo] FAIL {r.get('err', r.get('http'))}")
        return 0 if r["ok"] else 1
    if args.cmd == "file":
        out = Path(args.out) if args.out else None
        r = do_file(args.owner_repo, args.path, args.branch, out)
        if args.json:
            print(json.dumps(r, ensure_ascii=False, indent=2))
        else:
            print(r["url"] if out is None else f"[file] ok={r['ok']} http={r['http']} bytes={r['bytes']} -> {r['file']}")
        return 0 if r["ok"] else 1
    if args.cmd == "sshurl":
        cmd = ssh_clone_cmd(args.owner_repo)
        print(cmd)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
