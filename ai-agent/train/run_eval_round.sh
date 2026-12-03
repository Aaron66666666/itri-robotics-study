#!/bin/bash
# Evaluate one fine-tuned round: development sets (2 runs per command) and sealed set 4
# (3 runs, the round's final score).   train/run_eval_round.sh r3 eval_results/sft_r3_2026-12-04
cd "$(dirname "$0")/.." || exit 1
R=$1; OUT=$2; mkdir -p "$OUT"
MODEL="hf:$HOME/models/qwen2.5-3b-instruct+$HOME/models/agent-sft-$R/final"
for s in heldout3 heldout2 dev; do
  ~/train_venv/bin/python eval_team.py --set $s --modes single team --repeat 2 --model "$MODEL" \
    --out "$OUT/${s}_$R.json" 2>&1 | grep SUMMARY | sed "s/^/$R $s /"
done
~/train_venv/bin/python eval_team.py --set heldout4 --modes single team --repeat 3 --model "$MODEL" \
  --out "$OUT/heldout4_$R.json" 2>&1 | grep SUMMARY | sed "s/^/$R heldout4 /"
rm -f "${OUT:?}"/*.partial.jsonl
