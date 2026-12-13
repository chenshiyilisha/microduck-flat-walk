#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读：追占用 aic3104 capture 的 arecord 进程父链/cgroup/归属，判断是遗留占用还是常驻服务。
零副作用：仅读 /proc、ps、systemctl --no-pager，不 kill、不改服务。"""
import json
import os
import subprocess


def sh(cmd, t=20):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t)
        return (p.stdout.strip()[:3000], p.stderr.strip()[:500], p.returncode)
    except Exception as e:
        return ("ERR:" + str(e)[:200], "", -1)


def proc_cmdline(pid):
    """读 /proc/<pid>/cmdline，NUL 分隔转空格。"""
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            raw = f.read()
        return raw.replace(b"\x00", b" ").decode("utf-8", "replace").strip()
    except Exception:
        return ""


def proc_ppid(pid):
    try:
        with open("/proc/%d/status" % pid, encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("PPid:"):
                    return int(line.split()[1])
    except Exception:
        pass
    return 0


def proc_cgroup(pid):
    try:
        with open("/proc/%d/cgroup" % pid, encoding="utf-8", errors="replace") as f:
            return f.read().strip()[:2000]
    except Exception:
        return ""


def proc_start_utime(pid):
    """从 /proc/<pid>/stat 取 starttime(字段22) 与 utime/stime(14/15)，避免解析 comm 里的空格。"""
    try:
        with open("/proc/%d/stat" % pid, encoding="utf-8", errors="replace") as f:
            s = f.read()
        # comm 可能含空格/括号，取最后一个 ')' 之后
        rest = s[s.rfind(")") + 2:].split()
        # rest[0]=state, 11=utime(字段14), 12=stime, 19=starttime(字段22)
        return {"state": rest[0], "utime": rest[11], "stime": rest[12], "starttime": rest[19]}
    except Exception as e:
        return {"err": str(e)[:120]}


def find_arecord_pids():
    out = []
    try:
        for name in os.listdir("/proc"):
            if not name.isdigit():
                continue
            pid = int(name)
            cmd = proc_cmdline(pid)
            if cmd.startswith("arecord") or " arecord " in (" " + cmd + " "):
                out.append({"pid": pid, "cmdline": cmd})
    except Exception:
        pass
    return out


def main():
    ares = find_arecord_pids()
    tree = []
    seen = set()
    for a in ares:
        chain = []
        pid = a["pid"]
        for _ in range(12):
            if pid in seen or pid <= 0:
                break
            seen.add(pid)
            chain.append({
                "pid": pid,
                "cmdline": proc_cmdline(pid),
                "ppid": proc_ppid(pid),
                "stat": proc_start_utime(pid),
                "cgroup": proc_cgroup(pid),
            })
            pid = proc_ppid(pid)
        tree.append({"arecord_pid": a["pid"], "ancestor_chain": chain})

    ps_snapshot, _, _ = sh("ps -eo pid,ppid,user,lstart,stat,cmd --sort=start_time | grep -iE 'arecord|mediad|pet|kws|sound|ffmpeg|sox|systemd' | grep -v grep")
    systemctl_list, _, _ = sh("systemctl --no-pager --plain list-units --type=service --all 2>/dev/null | grep -iE 'audio|sound|pet|kws|record|mic|mediad|robot' ")
    fuser, fuser_err, fuser_rc = sh("fuser -v /dev/snd/* 2>&1")

    out = {
        "kind": "AUDIO_OWNER_TREE_BOARD",
        "arecord_pids": ares,
        "ancestor_trees": tree,
        "ps_snapshot": ps_snapshot,
        "systemctl_audio_units": systemctl_list,
        "fuser_snd": fuser,
        "fuser_err": fuser_err,
        "fuser_rc": fuser_rc,
    }
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
