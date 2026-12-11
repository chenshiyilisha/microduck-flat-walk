#!/usr/bin/env python3
"""Gradle 构建路径守卫：禁止从 Windows junction 路径编译（防 mergeLibDexDebug 假失败）。

现场教训（2026-12-03）：
- `E:/WorkBuddy` 是指向 `E:/WorkBuddyData/WorkBuddy` 的 NTFS junction。
  从 junction 路径执行 `./gradlew :app:assembleDebug --rerun-tasks` 时，
  `mergeLibDexDebug` 报 class 文件 "outside root directory"，看起来像代码错误，
  实际是同一文件被两条不同路径送进 dexing/transform。
- 正解：`./gradlew --stop` → `:core:clean :app:clean` → **真实路径** `--no-daemon`。
- `rm -rf` 构建产物会被安全阈值拦，必须用 Gradle 自己的 clean 任务。

本工具只做只读探测：
1. `--guard`：检查给定路径（默认脚本所在项目根）及 JAVA_HOME，输出 PATH_OK / PATH_JUNCTION / PATH_UNKNOWN。
2. `--selftest`：用合成路径做负对照，证明"改坏必红"，并纳入统一门禁自动发现。

用法：
  python tools/check_gradle_path.py --guard
  python tools/check_gradle_path.py --guard --path E:/WorkBuddy/.../microduck-android-app
  python tools/check_gradle_path.py --selftest
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
JDK = Path("E:/软件工具/OpenJdk17")


def classify_path(raw: str) -> tuple[str, str, str]:
    """返回 (verdict, real_path, reason)。不修改文件系统。"""
    if not raw or not os.path.isabs(raw):
        return "PATH_UNKNOWN", "", "路径必须是绝对路径"
    norm = os.path.normpath(raw)
    real = os.path.realpath(norm)
    if not os.path.exists(real):
        return "PATH_UNKNOWN", real, "解析后的路径不存在"
    if norm.casefold() != real.casefold():
        return "PATH_JUNCTION", real, (
            f"输入路径经重解析点跳转：{norm} -> {real}；Gradle/Kotlin daemon 可能混用两条路径"
        )
    return "PATH_OK", real, "输入路径即真实路径"


def jdk_ok() -> tuple[bool, str]:
    javac = JDK / "bin" / "javac.exe"
    if not javac.is_file():
        return False, f"缺 javac：{javac}（不要用 JRE，Gradle 会报 does not provide JAVA_COMPILER）"
    return True, str(javac)


def guard(path: str) -> int:
    verdict, real, reason = classify_path(path)
    ok, jdk_reason = jdk_ok()
    print(f"INPUT={path}")
    print(f"REAL={real}")
    print(f"VERDICT={verdict}")
    print(f"REASON={reason}")
    print(f"JDK={'OK' if ok else 'FAIL'} {jdk_reason}")
    if verdict != "PATH_OK" or not ok:
        print("HINT: cd 到 REAL 路径后执行 ./gradlew --stop && ./gradlew :core:clean :app:clean --no-daemon")
        return 1
    print("PATH_OK: 可用真实路径构建；仍建议 --stop + clean + --no-daemon")
    return 0


def selftest() -> int:
    cases = [
        ("真实路径判 OK", "E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/microduck-android-app", "PATH_OK"),
        ("junction 路径判红", "E:/WorkBuddy/2026-10-23-08-26-15/microduck-android-app", "PATH_JUNCTION"),
        ("不存在的路径不假绿", "E:/WorkBuddy/no-such-project", "PATH_UNKNOWN"),
        ("相对路径不假绿", "microduck-android-app", "PATH_UNKNOWN"),
    ]
    failed = 0
    for name, path, want in cases:
        got, _, _ = classify_path(path)
        ok = got == want
        print(("PASS" if ok else "FAIL") + f" {name} (got={got}, want={want})")
        if not ok:
            failed += 1
    # JDK 守卫负对照：指向不存在的 javac 必须红（用 monkeypatch 而非改系统文件）
    global JDK
    old = JDK
    JDK = Path("E:/软件工具/NotARealJdk")
    bad_ok, _ = jdk_ok()
    JDK = old
    good_ok, _ = jdk_ok()
    ok = (not bad_ok) and good_ok
    print(("PASS" if ok else "FAIL") + " JDK 守卫改坏必红 / 真实 JDK 为真绿")
    if not ok:
        failed += 1
    print(f"SELFTEST {len(cases) + 1 - failed}/{len(cases) + 1} passed")
    return 0 if failed == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--guard", action="store_true", help="构建前路径/JDK 守卫")
    ap.add_argument("--path", default=str(PROJECT), help="要检查的项目绝对路径")
    ap.add_argument("--selftest", action="store_true", help="负对照自检")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    return guard(args.path)


if __name__ == "__main__":
    sys.exit(main())
