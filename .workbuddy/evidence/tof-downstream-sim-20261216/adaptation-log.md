# autod 离线单测 harness — API 适配记录（2026-12-16）

## 目的
真机离线，用官方 autod 源码的 synthetic-frame 单元测试验证 L3 避障 / L4 帧语义 / L5 brain 消费 ToF 帧的纯逻辑。全程零板写、零 intent、零 torque、不连真机。

## 环境
- WSL2 / cargo 1.99.1 / GNU linker（Windows MSVC link.exe 缺 linker，故走 WSL）
- workspace = v0.15.1 完整树（control48-full firmware，23/23 crate）+ 注入官方 autod main 源码(.upstream/official-autod-main)
- CARGO_TARGET_DIR=/tmp/md_autod_target（临时，不改项目源码）

## 官方源码 vs 旧依赖的 3 处 API shim（仅改临时 harness，官方源码 .upstream/ 未动）
1. autod 加 `src/lib.rs` 只导出 brain/getup/map/obstacle 纯模块 ⇒ `cargo test --lib` 绕开 main.rs 的 daemon 接线（新版 API 与 v0.15.1 不匹配，28 处错误与纯逻辑无关）。
2. kinematics `Zone::Hit` 加 `height: f64` 字段（新版 obstacle.rs 读它做 MAX_HEIGHT 过滤）：enum 定义 + Reprojector 构造处(赋 point[2]) + 1 处测试解构(加 ..)。
3. duck-ipc-proto 加 `MapGridResult{res_m, origin:[f64;2], width, height, cells}`（新版 map.rs 期望，v0.15.1 无此类型）。

备份：`*.orig` 同目录。这些是离线测试适配，不改变待测逻辑（STOP/REACT 阈值、zone 分类、stale、confirm、brain 状态机全部原样执行）。

## 结果
`cargo test -p autod --lib --offline`：40 passed; 0 failed。含 ten_minutes_of_duck_stay_in_bounds、without_a_tof_the_duck_never_advances、an_obstacle_at_the_beak_turns_the_duck_away 等。

## 诚实边界
仿真通过 ≠ 真机可用 ≠ autod 已移植 ≠ 自主已落地。can_claim_* 全 false，ship=NOT_SHIPPABLE。
