#!/bin/bash
# All 84 sentences, three times each, with the real model: about 15 minutes. Ollama has to run, and no Gazebo meanwhile.
# Usage: scripts/eval_desk.sh [FOLDER_FOR_THE_RESULTS [options of eval_desk.py]]
source "$(dirname "$0")/env.sh"
OUT=${1:-$(mktemp -d)}
mkdir -p "$OUT"
for n in 24 18 12 30; do
  echo "== sentences_$n.json"
  ~/train_venv/bin/python "$WORK/scripts/eval_desk.py" --file "$WORK/sentences_$n.json" --out "$OUT/sentences_$n.json" "${@:2}" > "$OUT/sentences_$n.log" 2>&1
  grep '^FAIL\|^SUMMARY\|Error' "$OUT/sentences_$n.log"
done
echo "every answer: $OUT/sentences_*.log"
