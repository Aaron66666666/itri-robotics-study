#!/bin/bash
# All 84 sentences and 32 conversations, three times each, with the real model: about 10 minutes. Ollama has to run, and no Gazebo meanwhile.
# Usage: scripts/eval_desk.sh [FOLDER_FOR_THE_RESULTS [options of eval_desk.py]]
source "$(dirname "$0")/env.sh"
OUT=${1:-$(mktemp -d)}
mkdir -p "$OUT"
for n in sentences_24 sentences_18 sentences_12 sentences_30 talks_12 talks_12_new talks_8; do
  echo "== $n.json"
  ~/train_venv/bin/python "$WORK/scripts/eval_desk.py" --file "$WORK/$n.json" --out "$OUT/$n.json" "${@:2}" > "$OUT/$n.log" 2>&1
  grep '^FAIL\|^SUMMARY\|Error' "$OUT/$n.log"
done
echo "every answer: $OUT/*.log"
