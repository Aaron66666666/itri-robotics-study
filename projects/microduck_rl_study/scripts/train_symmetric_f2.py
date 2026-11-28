"""Experiment F2: experiment F plus the upstream left-right mirror loss.

F (train_cadence_f.py) walks sideways 19-27% faster than C but falls when it
turns RIGHT in place (19 of 64 robots at -0.6 rad/s, no pushes) while left
turns are fine: the policy became asymmetric. Upstream ships a bilateral
symmetry table for the 61-D observation (mjlab_microduck/tasks/symmetry.py),
off by default. F2 = F's task and rewards, with rsl_rl's mirror loss on
(SYMMETRY_CFG: use_mirror_loss, coefficient MIRROR_COEFF, default 0.5).

Run from the microduck_rl checkout, resuming from F:
    ~/rl/tools-venv/bin/uv run --locked python <this file> \\
        Mjlab-Velocity-Flat-MicroDuck-TrackV3F-Sym --env.scene.num-envs 4096 \\
        --agent.logger tensorboard --agent.resume True --agent.load-run <F run> \\
        --agent.load-checkpoint model_13994.pt --agent.max-iterations 2000 \\
        --agent.run-name track_v3_F2_sym
"""

import copy
import importlib.util
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("train_cadence_f", HERE / "train_cadence_f.py")
f = importlib.util.module_from_spec(spec)
spec.loader.exec_module(f)  # registers TrackV3 and TrackV3F

from mjlab.tasks.registry import load_env_cfg, load_rl_cfg, load_runner_cls, register_mjlab_task  # noqa: E402
from mjlab_microduck.tasks.symmetry import SYMMETRY_CFG  # noqa: E402

MIRROR_COEFF = float(os.environ.get("MIRROR_COEFF", "0.5"))
NEW_TASK = f.v3.BASE_TASK + "-TrackV3F-Sym"

rl_cfg = load_rl_cfg(f.v3.BASE_TASK)
sym = copy.deepcopy(SYMMETRY_CFG)
sym["mirror_loss_coeff"] = MIRROR_COEFF
rl_cfg.algorithm.symmetry_cfg = sym

register_mjlab_task(
    task_id=NEW_TASK,
    env_cfg=f.adjust_f(load_env_cfg(f.v3.BASE_TASK)),
    play_env_cfg=f.adjust_f(load_env_cfg(f.v3.BASE_TASK, play=True)),
    rl_cfg=rl_cfg,
    runner_cls=load_runner_cls(f.v3.BASE_TASK),
)
print(f"[f2_sym] registered {NEW_TASK}: F + mirror loss (coeff {MIRROR_COEFF})", flush=True)

if __name__ == "__main__":
    from mjlab.scripts.train import main

    sys.exit(main())
