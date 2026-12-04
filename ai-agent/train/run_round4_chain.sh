#!/bin/bash
# Round 4 chain (plan_top_model.md), agreed with the user on 2026-12-05 (up at 08:00, training
# may start right after the data):
#   1. self-training data with the best model so far until GEN_END, single-agent swaps included
#      (the single agent may now park one object in a free area, section 20)
#   2. free the GPU: unload every model Ollama holds
#   3. round-4 data: newest conversations first, so the cap of 4 per command keeps the
#      better model's answers; refused steps masked
#   4. fine-tuning (same settings as rounds 1-3, checkpoint every 50 steps)
#   5. evaluation: development sets and sealed set 4
#   6. round 3 on the same sets under the new swap rule (its own numbers are from the old rule)
#   setsid nohup train/run_round4_chain.sh "raw:agent-sft-r3+$HOME/models/agent-sft-r3-merged" 07:45 > /dev/null 2>&1 &
# After a stop during training (laptop taken out), continue from the last checkpoint:
#   setsid nohup train/run_round4_chain.sh resume > /dev/null 2>&1 &
cd "$(dirname "$0")/.." || exit 1
GEN_MODEL=$1; GEN_END=$2
R4=$HOME/models/agent-sft-r4; mkdir -p "$R4"; LOG=$R4/chain.log
DATA=$HOME/agent_train_data; GEN=$DATA/r4_self
EVAL=eval_results/sft_r4_2026-12-05
OLLAMA_URL=http://172.24.0.1:11434
say() { echo "$(date '+%m-%d %H:%M') $*" >> "$LOG"; }
unload_ollama() {   # keep_alive 0 unloads at once; otherwise a model stays on the GPU for 30 min
  for m in $(curl -s -m 10 "$OLLAMA_URL/api/ps" | python3 -c \
      "import json,sys; print(' '.join(x['name'] for x in json.load(sys.stdin).get('models', [])))" 2>/dev/null); do
    curl -s -m 60 "$OLLAMA_URL/api/generate" -d "{\"model\": \"$m\", \"keep_alive\": 0}" > /dev/null
    say "   unloaded $m from Ollama"
  done
}
RESUME=()
if [ "$GEN_MODEL" = resume ]; then
  RESUME=(--resume)
  say "4. training: resume from $(ls -d "$R4"/checkpoint-* | sort -t- -k2 -n | tail -1)"
else
  say "1. generation with $GEN_MODEL until $GEN_END"
  # more swaps now that the single agent can do them; "keep" and "already" were the team's
  # weakest (round 3: half of their examples had a refused step)
  MODEL=$GEN_MODEL WORKERS=3 WEIGHTS=keep=16,already=10,placeref=12,english=12,two=14,blocked=14,swap=12 \
    train/run_self_train_night.sh r4 "$GEN_END" "$GEN"
  say "   generation done: $(cat "$GEN"/w*/kept.jsonl | wc -l) conversations kept"
  say "2. free the GPU"
  unload_ollama
  say "3. round-4 data"
  ~/train_venv/bin/python train/prepare_sft.py --data "$GEN"/w*/ "$DATA"/r3_self/w1 "$DATA"/r3_self/w2 \
    "$DATA"/r2_placeref "$DATA"/round2 "$DATA" \
    --out "$DATA"/sft_r4 --mistakes mask --max-per-task 4 --tokenizer ~/models/qwen2.5-3b-instruct \
    >> "$LOG" 2>&1 || { say "   prepare failed"; exit 1; }
  say "4. training"
fi
~/train_venv/bin/python train/train_sft.py --base ~/models/qwen2.5-3b-instruct --data "$DATA"/sft_r4 \
  --out "$R4" --max-len 6144 --save-steps 50 "${RESUME[@]}" >> "$R4/train.out" 2>&1 || { say "   training failed"; exit 1; }
say "   $(grep DONE "$R4/train.out")"
say "5. evaluation"
mkdir -p "$EVAL"; cp "$R4/train_log.json" "$EVAL/"
train/run_eval_round.sh r4 "$EVAL" >> "$LOG" 2>&1
say "6. round 3 again under the new swap rule (section 20), for a fair comparison"
train/run_eval_round.sh r3 "$EVAL/r3_new_rules" >> "$LOG" 2>&1
say "all done"
