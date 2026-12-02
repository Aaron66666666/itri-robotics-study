#!/bin/bash
# Round-1 evaluation (plan item 6): the fine-tuned model and the untuned base on the
# same three command sets as Llama 3.1 8B, single agent and team, 2 runs each.
# Run after train_sft.py, with nothing else on the GPU (Ollama idle).
cd "$(dirname "$0")/.." || exit 1
OUT=eval_results/sft_r1_2026-12-03; mkdir -p "$OUT"
PY=~/train_venv/bin/python
BASE=$HOME/models/qwen2.5-3b-instruct
FT="hf:$BASE+$HOME/models/agent-sft-r1/final"
for s in heldout3 heldout2 dev; do
  $PY eval_team.py --set $s --modes single team --repeat 2 --model "$FT" --out "$OUT/${s}_r1.json" 2>&1 | grep SUMMARY | sed "s/^/r1 $s /"
done
for s in heldout3 heldout2 dev; do
  $PY eval_team.py --set $s --modes single team --repeat 2 --model "hf:$BASE" --out "$OUT/${s}_base.json" 2>&1 | grep SUMMARY | sed "s/^/base $s /"
done
rm -f "${OUT:?}"/*.partial.jsonl
