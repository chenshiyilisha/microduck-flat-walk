"""站立/迈步执行器 · 接线级集成测试（离线、不连板）。

关键：直接 exec 加载 md_stand_walk.py 的**真实 stage 函数源码**（跳过 SSH 连接和
主流程），注入 mock run/sample_state/safe_off，真跑 stage_a/b/c 的接线逻辑。
这测的是「stage 有没有正确调用判据、急停有没有真触发、前置有没有真拦」——
纯函数 selftest 抓不到这一层（上次 44° 假绿就藏在 stage 里）。

用法：
  printf 'x\\n' | PY -u md_stand_integration.py
退出码 0=全过，1=有失败。
"""
import os, sys, json, types

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "md_stand_walk.py")

with open(SRC, encoding="utf-8") as f:
    src = f.read()

# 取 imports/常量/Result/R（到 SSH 连接前） + 所有函数定义（到主流程 try 前）
MARK_SSH = "c = paramiko.SSHClient()"
MARK_MAIN = '\ntry:\n    if STAGE in ("A", "ALL"):'
assert MARK_SSH in src and MARK_MAIN in src, "源码结构变了，集成测试需同步"
head = src[:src.index(MARK_SSH)]
func_start = src.index("def run(", src.index(MARK_SSH))
funcs = src[func_start:src.index(MARK_MAIN)]
ns = {"__name__": "md_stand_walk_under_test", "__file__": SRC}
exec(compile(head + funcs, SRC, "exec"), ns)

stage_a, stage_b, stage_c = ns["stage_a"], ns["stage_b"], ns["stage_c"]
Result = ns["Result"]

ok = tot = 0
def chk(name, cond, detail=""):
    global ok, tot
    tot += 1; ok += 1 if cond else 0
    print("  [%s] %-30s %s" % ("PASS" if cond else "FAIL", name, detail), flush=True)

class Ctx:
    """注入 stage 的假环境：run 按命令子串返回预设输出，sample_state 返回预设帧。"""
    def __init__(self, outputs=None, samples=None):
        self.outputs = outputs or {}
        self.samples = samples if samples is not None else []
        self.calls = []
        self.safe_off_calls = 0
    def run(self, cmd, sudo=False, timeout=20):
        self.calls.append(cmd)
        for key, val in self.outputs.items():
            if key in cmd:
                return val
        return 0, ""
    def sample_state(self, seconds, interval):
        return self.samples, "\n".join(json.dumps(s) for s in self.samples[:2])
    def safe_off(self):
        self.safe_off_calls += 1

def install(ctx):
    ns["R"] = Result()
    ns["run"] = ctx.run
    ns["sample_state"] = ctx.sample_state
    ns["safe_off"] = ctx.safe_off
    ns["ENABLED_BY_US"] = False
    return ns["R"]

def frame(p=0.0, r=0.0, fallen=False, picked=False, pos=None):
    return dict(pitch=p, roll=r, fallen=fallen, picked_up=picked,
                pos=(pos if pos is not None else [0, 0, 0]))

HEALTH_OK = "robot healthy\nbattery 7.80 V (62%)\nbus ok\nimu ready"
PS_OK = "10115 ?  Ss  /opt/robot/robotd --config x"
def a_outputs(health=HEALTH_OK, ps=PS_OK):
    return {
        "systemctl is-active": (0, "active\n10115"),
        "ps -eo pid": (0, ps),
        "robotctl health": (0, health),
        "fuser": (0, "COMMAND\n/dev/ttyS2: root 10115 f.... robotd"),
        "policy list": (0, "slot0: seed-v5"),
        "robot --help": (0, "robot init enable relax rest"),
        "policy --help": (0, "policy load list"),
        "journalctl": (0, "no errors"),
    }

print("=== 接线级集成测试（真实 stage 源码 + mock SSH）===", flush=True)

# ---- A 正例：全绿 ----
ctx = Ctx(a_outputs())
R = install(ctx); a_ok = stage_a()
chk("stage_A_all_green", a_ok and R.all_ok(),
    "fails=%s" % [k for k, v in R.stages.items() if not v[0]])

# ---- A 负对照：ps 空输出（旧假绿会放过）----
ctx = Ctx(a_outputs(ps=""))
R = install(ctx); a_ok = stage_a()
chk("neg_A_empty_ps", (not a_ok) and (not R.stages["A_no_readonly_flag"][0]),
    "A_no_readonly_flag=%s" % R.stages["A_no_readonly_flag"][1])

# ---- A 负对照：degraded 健康 ----
ctx = Ctx(a_outputs(health="robot degraded\nbattery 7.80 V\nimu ready"))
R = install(ctx); a_ok = stage_a()
chk("neg_A_degraded", (not a_ok) and (not R.stages["A_health_healthy"][0]),
    "A_health_healthy=%s" % R.stages["A_health_healthy"][0])

# ---- A 负对照：低电压 ----
ctx = Ctx(a_outputs(health="robot healthy\nbattery 6.85 V\nimu ready"))
R = install(ctx); a_ok = stage_a()
chk("neg_A_low_volt", (not a_ok) and (not R.stages["A_voltage"][0]),
    "A_voltage=%s" % R.stages["A_voltage"][1])

def b_outputs(init_rc=0, init_out="HOME reached"):
    return {"robotctl robot init": (init_rc, init_out),
            "robotctl robot enable": (0, "policy enabled")}

# ---- B 正例：2° 站稳 ----
ctx = Ctx(b_outputs(), [frame(2.0, -1.5), frame(1.0, 0.5)])
R = install(ctx); b_ok = stage_b()
chk("stage_B_stand_ok", b_ok and R.stages["B_tilt_within"][0] and R.stages["B_no_fall"][0],
    "verdict within=%s no_fall=%s" % (R.stages["B_tilt_within"][0], R.stages["B_no_fall"][0]))

# ---- B 关键负对照：44°（旧代码会 PASS 并放行 C）----
ctx = Ctx(b_outputs(), [frame(44.0)])
R = install(ctx); b_ok = stage_b()
chk("neg_B_44deg", (not b_ok) and (not R.stages["B_tilt_within"][0]) and R.stages["B_no_fall"][0],
    "B_tilt_within=%s (必须 False), B_no_fall=%s (可 True)" %
    (R.stages["B_tilt_within"][0], R.stages["B_no_fall"][0]))

# ---- B 负对照：fallen 触发急停 ----
ctx = Ctx(b_outputs(), [frame(1.0, fallen=True)])
R = install(ctx); b_ok = stage_b()
chk("neg_B_fallen_safefoff", (not b_ok) and ctx.safe_off_calls == 1,
    "safe_off_calls=%d (必须 1)" % ctx.safe_off_calls)

# ---- B 负对照：picked_up 触发急停 ----
ctx = Ctx(b_outputs(), [frame(1.0, picked=True)])
R = install(ctx); b_ok = stage_b()
chk("neg_B_picked_safefoff", (not b_ok) and ctx.safe_off_calls == 1,
    "safe_off_calls=%d (必须 1)" % ctx.safe_off_calls)

# ---- B 负对照：无 gravity -> UNVERIFIED，不放行 ----
ctx = Ctx(b_outputs(), [frame(g=None) if False else dict(pitch=None, roll=None,
                        fallen=False, picked_up=False, pos=[0, 0, 0])])
R = install(ctx); b_ok = stage_b()
chk("neg_B_no_gravity", (not b_ok) and ("B_tilt" in R.stages),
    "B_tilt=%s" % R.stages.get("B_tilt", ("N/A", ""))[1][:60])

# ---- C 负对照：B_no_fall 失败时拒绝迈步 ----
R = install(Ctx())
R.set("B_tilt_within", True, "mock")
R.set("B_no_fall", False, "mock: fallen")
ctx = Ctx(); ctx.samples = [frame(pos=[0.5, 0.2, 0])]
ns["run"] = ctx.run; ns["sample_state"] = ctx.sample_state; ns["safe_off"] = ctx.safe_off
c_ok = stage_c()
chk("neg_C_precondition", (not c_ok) and (not R.stages["C_precondition"][0]),
    "C_precondition=%s" % R.stages["C_precondition"][1])

# ---- C 正例：B 全过 + 有位移 ----
R = install(Ctx())
R.set("B_tilt_within", True, "mock"); R.set("B_no_fall", True, "mock")
ctx = Ctx(); ctx.samples = [frame(pos=[0, 0, 0]), frame(pos=[0.2, 0.1, 0])]
ns["run"] = ctx.run; ns["sample_state"] = ctx.sample_state; ns["safe_off"] = ctx.safe_off
c_ok = stage_c()
chk("stage_C_disp_ok", c_ok and R.stages["C_displacement"][0],
    "disp detail=%s" % R.stages["C_displacement"][1][:60])

# ---- C 负对照：odom 恒0 -> UNVERIFIED 不冒充 PASS ----
R = install(Ctx())
R.set("B_tilt_within", True, "mock"); R.set("B_no_fall", True, "mock")
ctx = Ctx(); ctx.samples = [frame(pos=[0, 0, 0]), frame(pos=[0, 0, 0])]
ns["run"] = ctx.run; ns["sample_state"] = ctx.sample_state; ns["safe_off"] = ctx.safe_off
c_ok = stage_c()
chk("neg_C_odom_zero", (not c_ok) and ("UNVERIFIED" in R.stages["C_displacement"][1]),
    "C_displacement=%s" % R.stages["C_displacement"][1][:70])

# ---- C 负对照：迈步中 fallen ----
R = install(Ctx())
R.set("B_tilt_within", True, "mock"); R.set("B_no_fall", True, "mock")
ctx = Ctx(); ctx.samples = [frame(pos=[0, 0, 0]), frame(pos=[0.2, 0, 0], fallen=True)]
ns["run"] = ctx.run; ns["sample_state"] = ctx.sample_state; ns["safe_off"] = ctx.safe_off
c_ok = stage_c()
chk("neg_C_fallen", (not c_ok) and (not R.stages["C_no_fall"][0]),
    "C_no_fall=%s" % R.stages["C_no_fall"][0])

# ---- C 负对照：fallen 字段缺失 -> UNVERIFIED，不冒充「没摔倒」 ----
R = install(Ctx())
R.set("B_tilt_within", True, "mock"); R.set("B_no_fall", True, "mock")
ctx = Ctx(); ctx.samples = [frame(pos=[0, 0, 0]),
                            dict(frame(pos=[0.2, 0, 0]), fallen=None)]
ns["run"] = ctx.run; ns["sample_state"] = ctx.sample_state; ns["safe_off"] = ctx.safe_off
c_ok = stage_c()
chk("neg_C_missing_fallen", (not c_ok) and
    ("UNVERIFIED" in R.stages["C_no_fall"][1]),
    "C_no_fall=%s" % R.stages["C_no_fall"][1][:70])

# ---- 元负对照：模拟把 44° 判据改回旧假绿，测试必须变红 ----
# 注意 md_stand_walk.py 是 `from md_stand_judge import judge_tilt`，stage 查的是 ns 里
# 的绑定，不是模块属性——必须改 ns["judge_tilt"] 才能测到接线是否真依赖该判据。
orig = ns["judge_tilt"]
def bad_judge(samples, tilt_limit=3.0, fall_limit=45.0):
    d = orig(samples, tilt_limit, fall_limit)
    d["within"] = True  # 模拟旧 max(3,45) 的假绿
    d["verdict"] = "PASS" if d["no_fall"] else "FAIL"
    return d
ns["judge_tilt"] = bad_judge
try:
    ctx = Ctx(b_outputs(), [frame(44.0)])
    R = install(ctx); b_ok = stage_b()
    meta_red = b_ok  # 若接线真依赖 judge_tilt，改坏后 44° 会被误放行 -> b_ok=True
finally:
    ns["judge_tilt"] = orig
chk("meta_neg_broken_judge", meta_red,
    "故意改坏 judge_tilt 后 44° 被误放行=%s（必须 True 才证明测试敏感）" % meta_red)

print("INTEGRATION %d/%d %s" % (ok, tot, "ALL_PASS" if ok == tot else "FAIL"), flush=True)
raise SystemExit(0 if ok == tot else 1)
