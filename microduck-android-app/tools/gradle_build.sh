#!/usr/bin/env bash
# Gradle 构建统一入口：自动切到真实路径、停 daemon、强制 clean、禁用 daemon。
# 防 2026-12-03 的 junction 坑：E:/WorkBuddy 是 NTFS junction，真实路径是
# E:/WorkBuddyData/WorkBuddy；混用两条路径会让 mergeLibDexDebug 报
# class "outside root directory"，而且看起来像代码错误。
#
# 用法：
#   bash tools/gradle_build.sh :app:assembleDebug
#   bash tools/gradle_build.sh --no-clean :app:assembleDebug   # 已 clean 过时加速
#   bash tools/gradle_build.sh :app:assembleDebug :app:assembleRelease
set -euo pipefail

BASE="$(cd "$(dirname "$0")/.." && pwd)"
PY="python"
if [ -x "../microduck-software/.venv-mjlab/Scripts/python.exe" ]; then
  PY="../microduck-software/.venv-mjlab/Scripts/python.exe"
fi

# 关键：先把 junction 路径解析成真实路径，再交给 Gradle。
REAL="$($PY -c 'import os,sys;print(os.path.realpath(sys.argv[1]))' "$BASE")"
if [ "$REAL" != "$BASE" ]; then
  echo "PATH_RESOLVED $BASE -> $REAL"
fi
cd "$REAL"

export JAVA_HOME="E:/软件工具/OpenJdk17"
export PATH="$JAVA_HOME/bin:$PATH"

"$PY" tools/check_gradle_path.py --guard --path "$REAL" || exit 1

DO_CLEAN=1
if [ "${1:-}" = "--no-clean" ]; then
  DO_CLEAN=0
  shift
fi
[ $# -gt 0 ] || { echo "用法: bash tools/gradle_build.sh [--no-clean] <gradle tasks...>"; exit 2; }

echo "GRADLE_STOP (避免 Kotlin daemon 缓存 junction 路径输出)"
./gradlew --stop >/dev/null 2>&1 || true
if [ "$DO_CLEAN" -eq 1 ]; then
  echo "GRADLE_CLEAN :core:clean :app:clean"
  ./gradlew :core:clean :app:clean --no-daemon >/dev/null
fi
echo "GRADLE_BUILD $* (real path, no daemon)"
./gradlew "$@" --no-daemon
