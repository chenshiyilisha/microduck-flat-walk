"""OPTIONAL example: reward-threshold-gated push-robustness curriculum.

Borrowed concept from Rhoban/mjlab_microban (Apache-2.0) and adapted to the
MicroDuck mjlab stack's *functional* curriculum interface.

WHAT THIS IS
------------
A ready-to-attach curriculum recipe tying together two primitives already in
``mjlab_microduck.tasks.mdp``:

  * ``reward_based_staged_curriculum``  (added 2026-12-17, Rhoban-adapted):
    promotes a stage only when a reward's *mean* clears a threshold and a
    min-hold elapsed -- not on a fixed step counter.
  * each stage's ``set_event_params`` raises the live ``push_robot`` event's
    ``velocity_range``; ``set_weights`` optionally tightens a reward weight.

Net effect: learn clean walking first, then add push difficulty *only after
tracking quality is demonstrated*. Targets the long-standing "push recovery
can only be judged after the fact, not trained progressively" gap.

STAGE SCHEMA SEMANTICS (important, easy to get backwards)
---------------------------------------------------------
``reward_based_staged_curriculum`` compares the CURRENT stage's ``threshold``
to the reward mean; on promotion it applies the CURRENT stage's overrides and
then increments the index. Therefore for stage i:

  * ``threshold``        = the graduation bar to leave stage i
  * ``set_event_params`` = the difficulty that applies AFTER graduating (i->i+1)
  * ``set_weights``      = the reward weight that applies AFTER graduating

The stage table below follows that: stage 0 is "clean-walk" and its overrides
install the LIGHT push (what you get in stage 1). The final stage uses an
unreachable threshold so the index stops there.

NON-GOALS / SAFETY
------------------
  * NOT wired into the default velocity cfg. Nothing changes unless a caller
    explicitly invokes ``attach(cfg)``.
  * Pure additive. Does not touch any file the running #313 retrain loaded.
  * Offline-only: no board, no intent, no torque, no flashing.
  * ``ship_verdict`` stays NOT_SHIPPABLE; training-recipe artifact, not a gate.

USAGE (only when intentionally starting a fresh run with this curriculum)
-------------------------------------------------------------------------
In a copy of ``microduck_velocity_env_cfg.py`` (or a derived cfg), after the
base cfg is built with ``ENABLE_VELOCITY_PUSHES=True``::

    # start clean: no pushes while the gait bootstraps
    cfg.events["push_robot"].params["velocity_range"] = {
        "x": (0.0, 0.0), "y": (0.0, 0.0)}
    from tools.velocity_threshold_push_curriculum_example import attach
    attach(cfg)   # adds cfg.curriculum["threshold_push"]

Then train normally. Stage index is emitted by the curriculum return tensor.
``attach`` raises a clear error if ``push_robot`` or the reward term is
missing (fails loud, no silent no-op).

LICENSE: adapted from Apache-2.0 Rhoban/mjlab_microban; borrowed logic carries
the upstream attribution in docstrings. GPL-3.0 microban_sim ideas were NOT
copied here.
"""

from __future__ import annotations

DEFAULT_REWARD_TERM = "track_linear_velocity"
DEFAULT_MIN_HOLD_STEPS = 500  # env steps between promotions

# Thresholds are means of `_episode_sums[term] / max_episode_length_s`.
# track_linear_velocity is a Gaussian exp term (per-step value in [0,1]); its
# per-episode mean sits well below 1. 0.20/0.28/0.34 are deliberately modest
# gates -- EXAMPLES to tune against your own reward curves, not validated SOP.
# velocity_range = (min, max) m/s applied to BOTH x and y, matching the default
# push_robot event shape (microduck_velocity_env_cfg.py:404-414).
THRESHOLD_PUSH_STAGES = [
    {  # stage 0: clean walk -> graduate at 0.20 -> install LIGHT push
        "name": "clean-walk",
        "threshold": 0.20,
        "set_weights": {"action_rate_l2": -0.3},
        "set_event_params": {
            "push_robot": {
                "velocity_range": {"x": (-0.15, 0.15), "y": (-0.15, 0.15)}
            }
        },
    },
    {  # stage 1: light push -> graduate at 0.28 -> install MEDIUM push
        "name": "push-light",
        "threshold": 0.28,
        "set_weights": {"action_rate_l2": -0.5},
        "set_event_params": {
            "push_robot": {
                "velocity_range": {"x": (-0.30, 0.30), "y": (-0.30, 0.30)}
            }
        },
    },
    {  # stage 2: medium push -> graduate at 0.34 -> install STRONG push
        "name": "push-medium",
        "threshold": 0.34,
        "set_weights": {"action_rate_l2": -0.8},
        "set_event_params": {
            "push_robot": {
                "velocity_range": {"x": (-0.45, 0.45), "y": (-0.45, 0.45)}
            }
        },
    },
    {  # stage 3: strong push -> terminal, unreachable bar, no more overrides
        "name": "push-strong",
        "threshold": 9.9e9,
        "set_weights": {},
        "set_event_params": {},
    },
]


def attach(cfg, *, stages=None, reward_term=DEFAULT_REWARD_TERM,
           min_hold_steps=DEFAULT_MIN_HOLD_STEPS, name="threshold_push"):
    """Attach the threshold-gated push curriculum to ``cfg`` (explicit opt-in).

    Requires ``cfg.events["push_robot"]`` and ``cfg.rewards[reward_term]``.
    Raises KeyError on a missing prerequisite so a misconfigured run fails
    loud instead of silently training with no push curriculum.

    Returns the stage table actually attached (for logging/tests).
    """
    from mjlab.managers import CurriculumTermCfg
    from mjlab_microduck.tasks import mdp as microduck_mdp

    # Dependency note: reward_based_staged_curriculum lives in the training
    # stack (tasks/mdp.py), which is gitignored per project convention. On a
    # clean checkout it may be absent -- fail loud with a clear hint rather
    # than an opaque AttributeError later when the curriculum actually ticks.
    if not hasattr(microduck_mdp, "reward_based_staged_curriculum"):
        raise RuntimeError(
            "velocity_threshold_push_curriculum_example needs "
            "mjlab_microduck.tasks.mdp.reward_based_staged_curriculum; "
            "apply the 2026-12-17 Rhoban-adapted mdp.py addition first "
            "(see docs/active/...Rhoban仓库借鉴固化...2026-12-17.md item 1)"
        )

    stages = stages if stages is not None else THRESHOLD_PUSH_STAGES
    if "push_robot" not in cfg.events:
        raise KeyError(
            "threshold_push curriculum needs cfg.events['push_robot']; "
            "enable ENABLE_VELOCITY_PUSHES first"
        )
    if reward_term not in cfg.rewards:
        raise KeyError(
            f"threshold_push reward_term '{reward_term}' not in cfg.rewards"
        )
    cfg.curriculum[name] = CurriculumTermCfg(
        func=microduck_mdp.reward_based_staged_curriculum,
        params={
            "reward_term_name": reward_term,
            "stages": stages,
            "min_hold_steps": int(min_hold_steps),
        },
    )
    return stages


def _selftest():
    """Offline selftest: wiring + promotion chain on mocks. Zero GPU/env build."""
    import sys
    from types import SimpleNamespace

    sys.path.insert(0, "microduck-software/.upstream/mr65d-src/src")
    from mjlab.managers import CurriculumTermCfg
    from mjlab_microduck.tasks import mdp as microduck_mdp
    import torch

    ok, tot = 0, 0

    def check(cond, msg):
        nonlocal ok, tot
        tot += 1
        if cond:
            ok += 1
        else:
            print(f"  FAIL: {msg}")

    # --- attach() wiring on a minimal cfg double ---
    cfg = SimpleNamespace(events={"push_robot": object()},
                          rewards={"track_linear_velocity": object()},
                          curriculum={})
    stages = attach(cfg)
    check("threshold_push" in cfg.curriculum, "attach adds curriculum term")
    term = cfg.curriculum["threshold_push"]
    check(isinstance(term, CurriculumTermCfg), "term is CurriculumTermCfg")
    check(term.func is microduck_mdp.reward_based_staged_curriculum,
          "term.func is reward_based_staged_curriculum")
    check(term.params["reward_term_name"] == "track_linear_velocity",
          "reward term routed")
    check(len(term.params["stages"]) == 4, "4 stages attached")
    check(term.params["stages"][2]["set_event_params"]["push_robot"]
          ["velocity_range"]["x"] == (-0.45, 0.45), "strong push stage present")
    check(term.params["stages"][3]["threshold"] > 1e8,
          "terminal stage unreachable")

    # attach() fails loud on missing prerequisites
    for bad, label in [
        (SimpleNamespace(events={}, rewards={"track_linear_velocity": object()},
                         curriculum={}), "push_robot"),
        (SimpleNamespace(events={"push_robot": object()}, rewards={},
                         curriculum={}), "reward term"),
    ]:
        try:
            attach(bad)
            check(False, f"attach raises on missing {label}")
        except KeyError:
            check(True, f"attach raises on missing {label}")

    # --- promotion logic on a mock env ---
    class _RewardMgr:
        def __init__(self, sums):
            self._episode_sums = sums
            self.action_rate_l2 = SimpleNamespace(weight=-0.1)
        def get_term_cfg(self, name):
            return {"action_rate_l2": self.action_rate_l2}[name]

    class _EventMgr:
        def __init__(self):
            self.push = SimpleNamespace(
                params={"velocity_range": {"x": (0.0, 0.0), "y": (0.0, 0.0)},
                        "interval_range_s": (2.0, 4.0)})
        def get_term_cfg(self, name):
            return {"push_robot": self.push}[name]

    class _Env:
        def __init__(self, mean):
            self.num_envs = 4
            self.device = None
            self.common_step_counter = 0
            self.max_episode_length_s = 10.0
            # exp term in [0,1]: episode sum = mean * ep_len
            self.reward_manager = _RewardMgr(
                {"track_linear_velocity": torch.full((4,), mean * 10.0)})
            self.event_manager = _EventMgr()

    def stage_of(env):
        return env._md_reward_based_stage_state["stage"]

    func = microduck_mdp.reward_based_staged_curriculum
    ids = torch.arange(4)

    # below stage-0 gate (0.20) -> no promotion, no push
    env = _Env(0.10)
    func(env, ids, "track_linear_velocity", THRESHOLD_PUSH_STAGES,
         min_hold_steps=0)
    check(stage_of(env) == 0, "below threshold stays stage 0")
    check(env.event_manager.push.params["velocity_range"]["x"] == (0.0, 0.0),
          "no push applied below threshold")

    # clear 0.20 gate -> promote to stage 1, stage-0 overrides install LIGHT push
    env = _Env(0.25)
    func(env, ids, "track_linear_velocity", THRESHOLD_PUSH_STAGES,
         min_hold_steps=0)
    check(stage_of(env) == 1, "crossing 0.20 promotes to stage 1")
    check(env.event_manager.push.params["velocity_range"]["x"] == (-0.15, 0.15),
          "light push installed on promotion to stage 1")
    check(abs(env.reward_manager.action_rate_l2.weight - (-0.3)) < 1e-9,
          "action_rate weight tightened on promotion")

    # min_hold not elapsed -> no promotion even if reward cleared
    env = _Env(0.90)
    env.common_step_counter = 10
    func(env, ids, "track_linear_velocity", THRESHOLD_PUSH_STAGES,
         min_hold_steps=500)
    check(stage_of(env) == 0, "min_hold not elapsed blocks promotion")

    # NaN/Inf sums sanitize to 0 -> no promotion
    env = _Env(0.0)
    env.reward_manager._episode_sums["track_linear_velocity"] = torch.tensor(
        [float("nan"), float("inf"), -float("inf"), 0.0])
    func(env, ids, "track_linear_velocity", THRESHOLD_PUSH_STAGES,
         min_hold_steps=0)
    check(stage_of(env) == 0, "NaN/Inf sums do not promote")

    # repeated calls advance through all stages to terminal, no overshoot
    env = _Env(0.95)
    for _ in range(10):
        func(env, ids, "track_linear_velocity", THRESHOLD_PUSH_STAGES,
             min_hold_steps=0)
    check(stage_of(env) == 3, "advances to terminal stage and stops")
    check(env.event_manager.push.params["velocity_range"]["x"] == (-0.45, 0.45),
          "strong push installed at terminal stage")

    print(f"SELFTEST {'PASS' if ok == tot else 'FAIL'} {ok}/{tot}")
    return 0 if ok == tot else 1


if __name__ == "__main__":
    raise SystemExit(_selftest())
