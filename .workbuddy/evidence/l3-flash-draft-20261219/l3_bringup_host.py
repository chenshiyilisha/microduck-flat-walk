#!/usr/bin/env python3
"""2026-12-25 可落板资产统一上板执行器（dry_run 零 intent / 零物理动作）。

把已验证但当前 disabled 的资产真正落板并实证：
  1. 刷新 /etc/robot/kws/surface-gate.json 为当前真实板读数（旧文件先备份）
  2. enable+start kwsd.service（dry_run listener，ExecStart 无 --send-intent）
  3. 跑 l3_verify_board.py 注入模拟事件，确认 decode→bridge→BLOCKED 且无 intent
  4. enable+start kws-worker.service（单向 AF_UNIX client → kwsd，live dsnoop 采集）
  5. 观察 worker+kwsd 共存 10s：KWS_NONE 计数 / 误唤醒 / CPU / 内存 / 在役服务零影响
  6. 部署 md_tof_avoidance_probe_v2.py 到板端并 --selftest + --probe（只读订阅）
  7. 复核防变砖网 golden/live 与 robotd 在役配置未变

绝不发 intent / 不改 robotd.toml / 不切策略 / 不启 autonomous / 不碰 torque。
用法: <venv-paramiko>/python.exe l3_bringup_host.py
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import l3_flash_host as H  # noqa: E402  (复用 load_cred/Pinned/ROOT/STAGE)

ROOT = H.ROOT
STAGE = H.STAGE
OUT = ROOT / ".workbuddy/evidence/l3-bringup-and-tof-20261225.json"
UPLOADS = [
    (HERE / "l3_surface_gate_probe_board.py", "l3_surface_gate_probe_board.py"),
    (HERE / "l3_verify_board.py", "l3_verify_board.py"),
    (ROOT / ".workbuddy/evidence/_ssh_helper/md_tof_avoidance_probe_v2.py",
     "md_tof_avoidance_probe_v2.py"),
]
STAMP = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def board_json(out):
    i = out.find("{")
    if i < 0:
        return None
    try:
        return json.loads(out[i:])
    except Exception:
        return None


def main():
    for local, _ in UPLOADS:
        if not local.is_file():
            print("MISSING_LOCAL %s" % local)
            return 3
    password, user, host = H.load_cred()
    client = H.paramiko.SSHClient()
    client.set_missing_host_key_policy(H.Pinned())
    report = {"mode": "bringup_verified_onboard_assets_dryrun",
              "asof": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "board": host, "actions": {}, "uploaded": [], "ship_verdict": "NOT_SHIPPABLE"}
    try:
        client.connect(host, username=user, password=password, look_for_keys=False,
                       allow_agent=False, timeout=15, banner_timeout=15, auth_timeout=15)
        sftp = client.open_sftp()
        try:
            sftp.mkdir(STAGE)
        except IOError:
            pass
        for local, name in UPLOADS:
            sftp.put(str(local), STAGE + "/" + name)
            report["uploaded"].append(name)
        sftp.close()

        def sudo_run(cmd, timeout=180):
            stdin, so, se = client.exec_command("sudo -S -p '' " + cmd, timeout=timeout)
            stdin.write(password + "\n")
            stdin.flush()
            stdin.channel.shutdown_write()
            out = so.read().decode("utf-8", "replace")
            err = se.read().decode("utf-8", "replace")
            rc = so.channel.recv_exit_status()
            return {"rc": rc, "out": out.strip(), "err": err.strip()[-400:],
                    "out_tail": out.strip()[-1500:]}

        # 0) 落板前在役服务快照（证明零影响）
        a0 = sudo_run("systemctl is-active robotd.service tofd.service padd.service "
                      "mediad.service md-perception-ring.service md-perception-intent.service "
                      "md-safety-guard.service md-power-blackbox.service || true")
        report["actions"]["before_services"] = a0
        a0b = sudo_run("sha256sum /etc/robot/robotd.toml /opt/robot/daemon/current 2>&1 || true")
        report["actions"]["before_robotd"] = a0b

        # 1) 备份旧 surface-gate 并刷新真实读数
        bk = "/etc/robot/kws/surface-gate.pre-bringup-%s.json" % STAMP
        a1 = sudo_run("cp -a /etc/robot/kws/surface-gate.json %s && echo BACKUP_OK" % bk)
        report["actions"]["gate_backup"] = a1
        a2 = sudo_run("python3 -u %s/l3_surface_gate_probe_board.py" % STAGE)
        report["actions"]["surface_gate_probe"] = a2
        probe = board_json(a2["out"])
        report["probe"] = probe
        report["gate_backup_path"] = bk

        ok = bool(probe and probe.get("verdict") == "SURFACE_GATE_REAL_WRITTEN")
        # 2) enable + start kwsd（dry_run listener），先于 worker
        a3 = sudo_run("systemctl enable --now kwsd.service && sleep 2 && "
                      "systemctl is-active kwsd.service && systemctl is-enabled kwsd.service "
                      "&& ls -la /run/kwsd/kws.sock && "
                      "grep '^ExecStart=' /etc/systemd/system/kwsd.service", timeout=90)
        report["actions"]["kwsd_enable"] = a3

        # 3) dry_run 注入验证（消费者读真实 gate，不发 intent）
        a4 = sudo_run("python3 -u %s/l3_verify_board.py" % STAGE)
        report["actions"]["verify"] = a4
        verify = board_json(a4["out"])
        report["verify"] = verify

        # 4) enable + start kws-worker（单向 client + live dsnoop）
        a5 = sudo_run("systemctl enable --now kws-worker.service && sleep 10 && "
                      "systemctl is-active kws-worker.service kws-worker.service && "
                      "systemctl is-enabled kws-worker.service", timeout=90)
        report["actions"]["worker_enable"] = a5

        # 5) 共存实证：worker 事件、无 intent、无物理、CPU/内存、在役服务
        a6 = sudo_run("journalctl -u kwsd.service -u kws-worker.service --since '-40 seconds' "
                      "--no-pager -o cat 2>/dev/null | tail -40")
        report["actions"]["kws_journal"] = a6
        a7 = sudo_run("ps -eo pid,pcpu,pmem,etime,args | grep -E 'md-kws-worker|kwsd_consumer|arecord' | grep -v grep")
        report["actions"]["kws_processes"] = a7
        a8 = sudo_run("systemctl is-active robotd.service tofd.service padd.service "
                      "mediad.service md-perception-ring.service md-perception-intent.service "
                      "md-safety-guard.service md-power-blackbox.service || true")
        report["actions"]["after_services"] = a8
        a9 = sudo_run("sha256sum /etc/robot/robotd.toml /opt/robot/daemon/current 2>&1 || true")
        report["actions"]["after_robotd"] = a9
        a10 = sudo_run("journalctl -u robotd.service --since '-40 seconds' --no-pager -o cat 2>/dev/null "
                       "| grep -iE 'intent|robot.move|robot.do|robot.enable|autonomous' | tail -10 || true")
        report["actions"]["robotd_intent_lines"] = a10

        # 6) 部署 ToF 8x8 只读避障探针 v2 并板端实证
        a11 = sudo_run("install -m 644 -o root -g root %s/md_tof_avoidance_probe_v2.py "
                       "/usr/local/lib/md-perception-ring/md_tof_avoidance_probe_v2.py && "
                       "sha256sum /usr/local/lib/md-perception-ring/md_tof_avoidance_probe_v2.py && "
                       "python3 -u /usr/local/lib/md-perception-ring/md_tof_avoidance_probe_v2.py --selftest | tail -2"
                       % STAGE, timeout=90)
        report["actions"]["tof_deploy"] = a11
        a12 = sudo_run("python3 -u /usr/local/lib/md-perception-ring/md_tof_avoidance_probe_v2.py "
                       "--probe --frames 8 --timeout 15 "
                       "--out /tmp/tof-avoidance-probe-v2-20261225.json", timeout=90)
        report["actions"]["tof_probe"] = a12
        report["tof_probe"] = board_json(a12["out"])

        # 7) 防变砖网复核
        a13 = sudo_run("md-boot-check 2>&1 | tail -15 || true")
        report["actions"]["boot_check"] = a13

        report["host_rc"] = 0 if (
            ok
            and a3["rc"] == 0 and "active" in a3["out"].splitlines()
            and verify and verify.get("verdict") == "L3_DRYRUN_LINK_OK"
            and a5["rc"] == 0 and "active" in a5["out"].splitlines()
            and "SELFTEST" in a11["out"] and "ALL_PASS" in a11["out"]
            and a12["rc"] == 0 and "TOF_AVOIDANCE_PROBE_V2_OK" in a12["out"]
            and a0["out"] == a8["out"] and a0b["out"] == a9["out"]
        ) else 5
    finally:
        password = None
        client.close()

    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    print("[evidence] %s" % OUT)
    print("[host_rc] %d" % report.get("host_rc", -1))
    for k in ("surface_gate_probe", "kwsd_enable", "verify", "worker_enable", "tof_deploy", "tof_probe"):
        act = report["actions"].get(k) or {}
        print("[%s] rc=%s %s" % (k, act.get("rc"), (act.get("out_tail") or "")[:300].replace("\n", " | ")))
    return 0 if report.get("host_rc") == 0 else 4


if __name__ == "__main__":
    sys.exit(main())
