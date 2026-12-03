#!/bin/bash
# Round-2 evaluation (plan item 6): waits for train_sft.py to finish, then evaluates the
# round-2 model and re-runs round 1 on the same code (the single-agent policy fix 44c96e9
# came after the round-1 evaluation), single agent and team, 2 runs each.
cd "$(dirname "$0")/.." || exit 1
while pgrep -f "^$HOME/train_venv/bin/python train/train_sft.py" >/dev/null; do timeout 60 tail -f /dev/null; done
OUT=eval_results/sft_r2_2026-12-03; mkdir -p "$OUT"
cp ~/models/agent-sft-r2/train_log.json "$OUT/train_log.json" 2>/dev/null
[ -d ~/models/agent-sft-r2/final ] || { echo "no round-2 adapter (training stopped?)"; exit 1; }
PY=~/train_venv/bin/python
BASE=$HOME/models/qwen2.5-3b-instruct
for r in r2 r1; do
  FT="hf:$BASE+$HOME/models/agent-sft-$r/final"
  for s in heldout3 heldout2 dev; do
    $PY eval_team.py --set $s --modes single team --repeat 2 --model "$FT" --out "$OUT/${s}_$r.json" 2>&1 \
      | grep SUMMARY | sed "s/^/$r $s /"
  done
done
rm -f "${OUT:?}"/*.partial.jsonl
