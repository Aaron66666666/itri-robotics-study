#!/bin/bash
# Round 3 overnight chain (plan_top_model.md), so it finishes while nobody watches:
#   1. self-training data with the round-1 model until GEN_END
#   2. round-3 data: old + new, refused steps masked, at most 4 per command
#   3. fine-tuning (same settings as rounds 1-2, checkpoint every 50 steps)
#   4. evaluation: development sets and sealed set 4
#   5. if time is left before STOP_BY: the round-1 Ollama model on the development sets
#      (scores and speed against the Hugging Face runs)
#   setsid nohup train/run_round3_chain.sh 03:00 11:15 > /dev/null 2>&1 &
# After a stop during training (laptop taken out), continue from the last checkpoint:
#   setsid nohup train/run_round3_chain.sh resume "2026-12-04 23:00" > /dev/null 2>&1 &
cd "$(dirname "$0")/.." || exit 1
GEN_END=$1; STOP_BY=$2
R3=$HOME/models/agent-sft-r3; mkdir -p "$R3"; LOG=$R3/chain.log
EVAL=eval_results/sft_r3_2026-12-04
say() { echo "$(date '+%m-%d %H:%M') $*" >> "$LOG"; }
stop_s=$(date -d "$STOP_BY" +%s); [ "$stop_s" -le "$(date +%s)" ] && stop_s=$((stop_s + 86400))   # tomorrow
RESUME=()
if [ "$GEN_END" = resume ]; then
  RESUME=(--resume)
  say "3. training: resume from $(ls -d "$R3"/checkpoint-* | sort -t- -k2 -n | tail -1)"
else
  say "1. generation until $GEN_END"
  train/run_self_train_night.sh r1 "$GEN_END" ~/agent_train_data/r3_self
  say "   generation done: $(cat ~/agent_train_data/r3_self/w*/kept.jsonl | wc -l) conversations kept"
  say "2. round-3 data"
  ~/train_venv/bin/python train/prepare_sft.py --data ~/agent_train_data ~/agent_train_data/round2 \
    ~/agent_train_data/r2_placeref ~/agent_train_data/r3_self/w1 ~/agent_train_data/r3_self/w2 \
    --out ~/agent_train_data/sft_r3 --mistakes mask --max-per-task 4 --tokenizer ~/models/qwen2.5-3b-instruct \
    >> "$LOG" 2>&1 || { say "   prepare failed"; exit 1; }
  say "3. training"
fi
~/train_venv/bin/python train/train_sft.py --base ~/models/qwen2.5-3b-instruct --data ~/agent_train_data/sft_r3 \
  --out "$R3" --max-len 6144 --save-steps 50 "${RESUME[@]}" >> "$R3/train.out" 2>&1 || { say "   training failed"; exit 1; }
say "   $(grep DONE "$R3/train.out")"
say "4. evaluation"
mkdir -p "$EVAL"; cp "$R3/train_log.json" "$EVAL/"
train/run_eval_round.sh r3 "$EVAL" >> "$LOG" 2>&1
if [ "$(date +%s)" -lt $((stop_s - 1500)) ]; then
  say "5. round 1 in Ollama (raw prompts) on the development sets"
  curl -s -m 5 http://172.24.0.1:11434/api/version >/dev/null || {
    /mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe -NoProfile -Command \
      'foreach ($n in "OLLAMA_NUM_PARALLEL","OLLAMA_FLASH_ATTENTION","OLLAMA_KV_CACHE_TYPE","OLLAMA_HOST") { Set-Item -Path "env:$n" -Value ([Environment]::GetEnvironmentVariable($n,"User")) }; Start-Process "$env:LOCALAPPDATA\Programs\Ollama\ollama app.exe"'
    timeout 90 tail -f /dev/null; }
  for s in heldout3 heldout2 dev; do
    ~/train_venv/bin/python eval_team.py --set $s --modes single team --repeat 2 \
      --model "raw:agent-sft-r1+$HOME/models/agent-sft-r1-merged" --out "$EVAL/${s}_r1_ollama.json" 2>&1 \
      | grep SUMMARY | sed "s/^/r1-ollama $s /" >> "$LOG"
  done
  rm -f "${EVAL:?}"/*.partial.jsonl
else
  say "5. skipped (not enough time before $STOP_BY)"
fi
say "all done"
