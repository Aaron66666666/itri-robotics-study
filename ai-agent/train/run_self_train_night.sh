#!/bin/bash
# Overnight self-training data (plan_top_model.md section 4): the fine-tuned model runs
# generated commands itself; two generators share the GPU. A generator that stops
# early (WSL restart, sleep) is started again with a new seed until the end time. After a
# shutdown, run the same command again: data is appended, and the seeds differ per start.
#   train/run_self_train_night.sh r1 07:00 ~/agent_train_data/r3_self
# With the model served by Ollama (several requests at once, much faster than Hugging Face):
#   MODEL=raw:agent-sft-r3+$HOME/models/agent-sft-r3-merged WORKERS=3 train/run_self_train_night.sh r3 09:00 OUT
# CATEGORIES="list_where swap" makes only those kinds of command (2026-12-15).
cd "$(dirname "$0")/.." || exit 1
R=$1; END=$2; OUT=$3
MODEL=${MODEL:-"hf:$HOME/models/qwen2.5-3b-instruct+$HOME/models/agent-sft-$R/final"}
WORKERS=${WORKERS:-2}
START_MIN=$(( $(date +%s) / 60 % 100000 ))   # new seeds after a shutdown and restart: no repeats
end_s=$(date -d "$END" +%s); [ "$end_s" -le "$(date +%s)" ] && end_s=$((end_s + 86400))
worker() {   # $1: worker number
  local k=0
  while [ "$(date +%s)" -lt $((end_s - 300)) ]; do
    ~/train_venv/bin/python tools/gen_train_data.py --model "$MODEL" --out "$OUT/w$1" --seed $((START_MIN * 10 + 100000 * $1 + k)) \
      --until "$END" --best-of 2 --retries 4 --want-clean \
      --weights ${WEIGHTS:-keep=14,placeref=12,english=12,two=14,blocked=12,swap=6} \
      ${CATEGORIES:+--categories $CATEGORIES} >> "$OUT/w$1.log" 2>&1
    k=$((k + 1))
    echo "$(date +%H:%M) worker $1 run $k ended" >> "$OUT/restarts.log"
    timeout 30 tail -f /dev/null
  done
}
mkdir -p "$OUT"
for w in $(seq 1 "$WORKERS"); do
  worker "$w" &
  [ "$w" -lt "$WORKERS" ] && timeout 90 tail -f /dev/null   # stagger the model loads
done
wait
