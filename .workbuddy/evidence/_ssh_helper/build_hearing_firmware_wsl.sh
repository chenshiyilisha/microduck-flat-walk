#!/bin/bash
# 在 WSL MicroDuckUbuntu 里编译 hearing-backport 固件，避开宿主 bash 的 $PATH 展开问题。
set -o pipefail
export PATH="/root/.cargo/bin:/root/.local/bin:$PATH"
# 用 WSL 原生 Linux zig（/root/.local/bin/zig wrapper → /root/.local/opt/zig-0.17.1/zig），
# 不用 Windows .exe（会把 /root/... 误解释成 E:\root\... 导致缓存路径混淆）。
export CARGO_ZIGBUILD_ZIG_PATH="/root/.local/bin/zig"
cd /mnt/e/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/b-v60-mouth-family-20261222 || exit 1
echo "cargo=$(which cargo) zc=$(which cargo-zigbuild) zig=$($CARGO_ZIGBUILD_ZIG_PATH version 2>&1)"
echo "=== cross build aarch64 ==="
cargo zigbuild --release --target aarch64-unknown-linux-gnu.2.31 -p robotd 2>&1 | tail -20
echo "BUILD_RC=${PIPESTATUS[0]}"
