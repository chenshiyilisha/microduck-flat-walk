#!/usr/bin/env python3
"""录制真机 robotd 回包（只读）→ 离线回放给判据。

借鉴一手：fanhao375/microduck-replica 的 Studio README
「dev/record_robotd.py 在鸭子上只读录一份 robotd 的真实回包（给假 robotd 和测试用）」。
本项目录制产物落在 .workbuddy/evidence/<name>/，含：
  <name>.ndjson     robotctl monitor --json 的原始状态帧
  <name>.health.json  robotctl health --json 的一次回包
  <name>.meta.json    采集侧墙钟 captured_at_epoch + 源 + 帧数（判新鲜度用）

安全边界（沿用已归档探针 md_machine_probe.py）：
  - 口令只从 MD_SSH_PASS 环境变量 pop 一次，不进 argv / 文件 / 日志 / 文档 / git
  - SSH 主机指纹锚定，不匹配立即拒连
  - 只执行两条只读 robotctl 命令，白名单写死，不接受任意命令
  - 产物只写 .workbuddy/evidence/ 下，不碰配置、不重启服务、不改硬件

用法：
  printf '<口令>\n' | MD_SSH_PASS="$(cat)" MD_HOST=<ip> python md_record_robotd.py record --name NAME --seconds 8
  python md_record_robotd.py replay .workbuddy/evidence/NAME/<name>.ndjson
  python md_record_robotd.py selftest
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
EVIDENCE_ROOT = ROOT / ".workbuddy" / "evidence"

HOST = os.environ.pop("MD_HOST", None) or "192.168.50.216"
USER = "radxa"
PW = os.environ.pop("MD_SSH_PASS", None)
EXPECTED_FP = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"

# 只读命令白名单（唯一允许的两条；不接受外部传入）
CMD_MONITOR = "robotctl monitor --json"
CMD_HEALTH = "robotctl health --json"
ALLOWED_CMDS = (CMD_MONITOR, CMD_HEALTH)


def _fp(key) -> str:
    # 必须与 md_health_probe.py / md_machine_probe.py 完全一致：paramiko 公钥
    # get_base64() 解出 DER → sha256 → base64。旧 as_bytes()/hexdigest() 既无此方法
    # 也与锚点格式不符，导致录制链连不上板（真 bug，2026-12-01 修）。
    raw = base64.b64decode(key.get_base64())
    return "SHA256:" + base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")


def _ssh_client():
    import paramiko

    class Pinned(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, client, hostname, key):
            got = _fp(key)
            print("HOSTKEY " + ("MATCH" if got == EXPECTED_FP else "MISMATCH"))
            if got != EXPECTED_FP:
                raise paramiko.SSHException("HOSTKEY_MISMATCH")

    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(Pinned())
    if not PW:
        raise RuntimeError("MD_SSH_PASS 未设置（口令只能经环境变量一次传入）")
    c.connect(HOST, username=USER, password=PW, look_for_keys=False, allow_agent=False,
              timeout=12, banner_timeout=12, auth_timeout=12)
    return c


def _bundle_dir(name: str) -> Path:
    if not name or not all(ch.isalnum() or ch in "-_" for ch in name):
        raise ValueError("name 只允许字母数字、连字符、下划线")
    d = EVIDENCE_ROOT / name
    d.mkdir(parents=True, exist_ok=True)
    return d


def _write_bundle(d: Path, name: str, frames: list[dict], health_text: str | None,
                  captured_at: float, host: str) -> dict:
    """把采集结果 + 采集侧墙钟落盘；返回 meta。"""
    nd = d / f"{name}.ndjson"
    hp = d / f"{name}.health.json"
    mp = d / f"{name}.meta.json"
    with nd.open("w", encoding="utf-8") as f:
        for obj in frames:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")
    if health_text:
        try:
            parsed = json.loads(health_text)
        except json.JSONDecodeError:
            parsed = {"_raw": health_text[:2000], "_parse_error": True}
        hp.write_text(json.dumps(parsed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        hp.write_text(json.dumps({"_error": "health 未取到"}, ensure_ascii=False) + "\n", encoding="utf-8")
    meta = {
        "captured_at_epoch": captured_at,
        "captured_at_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(captured_at)),
        "source": "robotctl",
        "host": host,
        "commands": list(ALLOWED_CMDS),
        "frames": len(frames),
        "hostkey_policy": "pinned",
        "note": "真回包录制；口令不落盘；帧内 t 是相对秒数，新鲜度以 captured_at_epoch 为准",
    }
    mp.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return meta


def cmd_record(args) -> int:
    d = _bundle_dir(args.name)
    captured = time.time()          # 采集侧墙钟：在发起 health 前取
    c = _ssh_client()
    health_text = None
    try:
        _, so, se = c.exec_command(CMD_HEALTH, timeout=25)
        health_text = so.read().decode("utf-8", errors="replace")
        if not health_text.strip():
            print(f"health 空回包：{se.read().decode('utf-8', errors='replace')[:200]}", file=sys.stderr)
        chan = c.get_transport().open_session()
        chan.settimeout(2)
        chan.exec_command(CMD_MONITOR)
        buf = b""
        frames = []
        deadline = time.time() + args.seconds
        while time.time() < deadline:
            try:
                chunk = chan.recv(65536)
            except Exception:
                break
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    obj = json.loads(line.decode("utf-8", errors="replace"))
                except json.JSONDecodeError:
                    continue
                if isinstance(obj, dict):
                    # 兼容两代 robotctl monitor 帧格式（2026-12-22 契约漂移修复）：
                    #   旧式：{"joints":[...], "safety":{...}}
                    #   新式：{"jsonrpc":"2.0","method":"robot.state","params":{"joints":[...],"safety":{...}}}
                    # parse_state() 对 params 子对象已验证可取 joints/gravity，故存 params 本身，
                    # 并附 _frame_wrapper 保留 method 供追溯；无 joints 的一律不收（负对照）。
                    if "joints" in obj:
                        frames.append(obj)
                    elif isinstance(obj.get("params"), dict) and "joints" in obj["params"]:
                        inner = dict(obj["params"])
                        inner["_frame_wrapper"] = {k: obj[k] for k in ("method", "t") if k in obj}
                        frames.append(inner)
        meta = _write_bundle(d, args.name, frames, health_text, captured, HOST)
        print(json.dumps({"verdict": "RECORDED", "dir": str(d), "frames": meta["frames"],
                          "captured_at_epoch": meta["captured_at_epoch"]}, ensure_ascii=False))
        return 0
    finally:
        c.close()


def cmd_replay(args) -> int:
    """离线回放：把真回包直接喂给同一判据（不连板、不碰口令）。"""
    sys.path.insert(0, str(HERE))
    from md_monitor_judge import load_inputs, judge  # 与工具台 monitor_judge 同一函数

    p = Path(args.bundle)
    if not p.is_file():
        print(f"bundle 不存在：{p}", file=sys.stderr)
        return 2
    frames, health, meta = load_inputs(str(p), str(p.with_suffix(".health.json")))
    result = judge(frames, health, meta=meta)
    result["replayed_from"] = str(p)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["verdict"] == "PASS" else 1


def _selftest() -> int:
    """离线闭环：合成帧 → 写 bundle → judge；篡改 meta 时间必须翻 UNVERIFIED。"""
    import shutil
    fake_root = Path(os.environ.get("TMPDIR", "/tmp")) / f"md-record-selftest-{os.getpid()}"
    rows = []

    def row(name, got, expect):
        rows.append((name, got, expect))

    global EVIDENCE_ROOT, PW
    orig_root, orig_pw = EVIDENCE_ROOT, PW
    # 注入可识别的测试口令：若在产物中出现，下面断言必须翻红（避免 PW=None 时恒真假绿）
    PW = "SELFTEST_LEAK_CANARY_9f3a"
    try:
        EVIDENCE_ROOT = fake_root
        d = _bundle_dir("selftest")
        now = time.time()
        frames = [{"t": i * 0.1, "joints": [0.0] * 15,
                   "safety": {"gravity": [0.0, 0.0, -1.0]}} for i in range(3)]
        health = json.dumps({"robot": {"healthy": True, "imu": {"consecutive_stale_blocks": 2}}})
        meta = _write_bundle(d, "selftest", frames, health, now, "mock")
        row("bundle_files", all((d / f"selftest.{s}").is_file() for s in ("ndjson", "health.json", "meta.json")), True)
        row("meta_fresh", meta["captured_at_epoch"] <= now, True)

        sys.path.insert(0, str(HERE))
        from md_monitor_judge import load_inputs, judge
        nd = d / "selftest.ndjson"
        f2, h2, m2 = load_inputs(str(nd), str(d / "selftest.health.json"))
        row("replay_fresh_pass", judge(f2, h2, meta=m2)["verdict"], "PASS")
        # 负对照：meta 墙钟改旧 → 同一批数据必须降 UNVERIFIED（陈旧≠数据错）
        (d / "selftest.meta.json").write_text(
            json.dumps({**meta, "captured_at_epoch": now - 3600}), encoding="utf-8")
        _, _, m3 = load_inputs(str(nd), str(d / "selftest.health.json"))
        row("neg_stale_meta", judge(f2, h2, meta=m3)["verdict"], "UNVERIFIED")
        # 负对照：口令不写产物
        blob = "".join(p.read_text(encoding="utf-8") for p in d.iterdir() if p.is_file())
        row("no_password_in_bundle", PW not in blob, True)
    finally:
        EVIDENCE_ROOT, PW = orig_root, orig_pw
        shutil.rmtree(fake_root, ignore_errors=True)

    ok = sum(g == e for _, g, e in rows)
    for name, got, expect in rows:
        print(f"  [{'ok' if got == expect else 'FAIL':4s}] {name:24s} expect={expect!s:6s} got={got!s}")
    print(f"SELFTEST {ok}/{len(rows)} {'ALL_PASS' if ok == len(rows) else 'FAILED'}")
    return 0 if ok == len(rows) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="真机回包录制（只读）与离线回放")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("record", help="SSH 上板录 monitor+health（口令经 MD_SSH_PASS）")
    p.add_argument("--name", required=True)
    p.add_argument("--seconds", type=float, default=8.0)
    p.set_defaults(fn=cmd_record)
    p = sub.add_parser("replay", help="离线回放 bundle 给判据")
    p.add_argument("bundle")
    p.set_defaults(fn=cmd_replay)
    sub.add_parser("selftest", help="离线自检含负对照").set_defaults(fn=lambda a: _selftest())
    args = ap.parse_args()
    if not hasattr(args, "fn"):
        ap.print_help()
        return 2
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
