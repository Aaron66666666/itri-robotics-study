#!/bin/bash
# 2026-11-28 afternoon: experiment F2 (F + mirror loss), then the full evaluation vs C and F.
set -u
LOG=~/rl/run_f2.log
exec >> "$LOG" 2>&1
STUDY=~/itri-robotics-study/projects/microduck_rl_study/scripts
UV=~/rl/tools-venv/bin/uv
cd ~/rl/microduck_rl
R=logs/rsl_rl/velocity
echo "[$(date +%T)] train track_v3_F2_sym start"
$UV run --locked python $STUDY/train_symmetric_f2.py Mjlab-Velocity-Flat-MicroDuck-TrackV3F-Sym \
  --env.scene.num-envs 4096 --agent.logger tensorboard --agent.resume True \
  --agent.load-run 2026-11-28_10-18-17_track_v3_F --agent.load-checkpoint model_13994.pt \
  --agent.max-iterations 2000 --agent.run-name track_v3_F2_sym > ~/rl/train_track_v3_F2.log 2>&1 < /dev/null
echo "[$(date +%T)] train exit=$?"
last() { d=$(ls -td $R/*_$1 | head -1); echo "$d/$(ls $d | grep -E '^model_[0-9]+\.pt$' | sort -V | tail -1)"; }
C=$R/2026-11-26_00-47-33_track_v3_C/model_11995.pt; F=$R/2026-11-28_10-18-17_track_v3_F/model_13994.pt; F2=$(last track_v3_F2_sym)
echo "[$(date +%T)] checkpoints: $C $F $F2"
MUJOCO_GL=egl .venv/bin/python $STUDY/eval_fixed_cmd.py --checkpoints "$C" "$F2" --num-envs 64 --seconds 20 --pushes off \
  --json-out ~/rl/eval/flatCF2_push_off.json > ~/rl/eval/flatCF2_push_off.log 2>&1
echo "[$(date +%T)] eval off exit=$?"
MUJOCO_GL=egl .venv/bin/python $STUDY/eval_fixed_cmd.py --checkpoints "$C" "$F" "$F2" --commands 0,0,-0.8 0,0,-0.6 0,0,-0.3 0,0,0.3 0,0,0.6 0,0,0.8 0.2,0,-0.4 0.2,0,0.4 \
  --num-envs 64 --seconds 20 --pushes off --json-out ~/rl/eval/turns_CFF2.json > ~/rl/eval/turns_CFF2.log 2>&1
echo "[$(date +%T)] turns exit=$?"
MUJOCO_GL=egl .venv/bin/python $STUDY/eval_fixed_cmd.py --checkpoints "$C" "$F2" --num-envs 256 --seconds 20 --pushes on \
  --json-out ~/rl/eval/flatCF2_push_on_256.json > ~/rl/eval/flatCF2_push_on_256.log 2>&1
echo "[$(date +%T)] eval on 256 exit=$?"
MUJOCO_GL=egl .venv/bin/python $STUDY/probe_cmd_grid.py --checkpoint "$F2" --out ~/rl/probe/F2_sweep.json > ~/rl/probe/F2_sweep.log 2>&1
echo "[$(date +%T)] probe exit=$?"
MUJOCO_GL=egl .venv/bin/python $STUDY/gait_analysis.py --checkpoint "$F2" \
  --commands 0.3,0,0 0.5,0,0 0,0.3,0 0,0.5,0 0,-0.3,0 0,0,0 --json-out ~/rl/gait/F2_gait.json > ~/rl/gait/F2_gait.log 2>&1
echo "[$(date +%T)] gait exit=$?"
$UV run --locked python scripts/export.py Mjlab-Velocity-Flat-MicroDuck --checkpoint-file "$F2" \
  --onnx-file ~/rl/exports/walk_v3_F2_$(basename "$F2" .pt | sed 's/model_//').onnx > ~/rl/export_v3_F2.log 2>&1
echo "[$(date +%T)] export exit=$?"
echo "[$(date +%T)] ALL DONE"
