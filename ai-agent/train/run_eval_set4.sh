#!/bin/bash
# Sealed set 4 (heldout_cases.HELDOUT4): the final score of a finished round, 3 runs per command.
#   train/run_eval_set4.sh OUT_DIR r1 r2
cd "$(dirname "$0")/.." || exit 1
OUT=$1; shift; mkdir -p "$OUT"
BASE=$HOME/models/qwen2.5-3b-instruct
for r in "$@"; do
  ~/train_venv/bin/python eval_team.py --set heldout4 --modes single team --repeat 3 \
    --model "hf:$BASE+$HOME/models/agent-sft-$r/final" --out "$OUT/heldout4_$r.json" 2>&1 | grep SUMMARY | sed "s/^/$r /"
done
rm -f "${OUT:?}"/*.partial.jsonl
