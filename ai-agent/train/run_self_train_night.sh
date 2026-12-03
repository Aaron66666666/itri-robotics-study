#!/bin/bash
# Overnight self-training data (plan_top_model.md section 4): the fine-tuned model runs
# generated commands itself; two generators share the GPU. A generator that stops
# early (WSL restart, sleep) is started again with a new seed until the end time. After a
# shutdown, run the same command again: data is appended, and the seeds differ per start.
#   train/run_self_train_night.sh r1 07:00 ~/agent_train_data/r3_self
cd "$(dirname "$0")/.." || exit 1
R=$1; END=$2; OUT=$3
MODEL="hf:$HOME/models/qwen2.5-3b-instruct+$HOME/models/agent-sft-$R/final"
START_MIN=$(( $(date +%s) / 60 % 100000 ))   # new seeds after a shutdown and restart: no repeats
end_s=$(date -d "$END" +%s); [ "$end_s" -le "$(date +%s)" ] && end_s=$((end_s + 86400))
worker() {   # $1: worker number
  local k=0
  while [ "$(date +%s)" -lt $((end_s - 300)) ]; do
    ~/train_venv/bin/python tools/gen_train_data.py --model "$MODEL" --out "$OUT/w$1" --seed $((START_MIN * 10 + 100000 * $1 + k)) \
      --until "$END" --best-of 2 --retries 4 \
      --weights keep=14,placeref=12,english=12,two=14,blocked=12,swap=6 >> "$OUT/w$1.log" 2>&1
    k=$((k + 1))
    echo "$(date +%H:%M) worker $1 run $k ended" >> "$OUT/restarts.log"
    timeout 30 tail -f /dev/null
  done
}
mkdir -p "$OUT"
worker 1 & timeout 90 tail -f /dev/null; worker 2 &   # stagger the model loads
wait
