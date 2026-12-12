#!/bin/bash
# The next self-training round in one command (plan_top_model.md section 5), agreed with the
# user on 2026-12-05: the laptop stays on overnight for the data.
#   1. merge the previous round's LoRA (CPU) and import it into Ollama
#   2. the previous round in Ollama: development sets and set 4 (speed, and that 8-bit keeps the scores)
#   3. self-training data with that model until GEN_END
#   4. free the GPU, build round R's data (newest conversations first, at most 4 per command)
#   5. fine-tuning (same settings as rounds 1-4, checkpoint every 50 steps)
#   6. evaluation of round R: development sets and sealed set 4, then round R in Ollama too
#   setsid nohup train/run_next_round.sh 5 07:30 > /dev/null 2>&1 &
# Every step skips what is already done, so after a stop (games, laptop taken out) the same
# command continues where it stopped; generation ends at the time saved on the first start.
# GEN_END none: no new data, only prepare the existing conversations again (round 7, one night:
#   EPOCHS=1 setsid nohup train/run_next_round.sh 7 none > /dev/null 2>&1 &
# EPOCHS=... passes over the data (default 2), saved on the first start so a resumed run keeps it.
# WEIGHTS=... sets the command mix of the generators (default: round 6's; round 5 failed swaps
# and both objects into one area on the development sets, 2026-12-07).
cd "$(dirname "$0")/.." || exit 1
R=$1; GEN_END=$2; P=$((R - 1))
[ "$R" -ge 4 ] 2>/dev/null && [ -n "$GEN_END" ] || { echo "usage: $0 ROUND GEN_END (e.g. 5 07:30, or 7 none)"; exit 1; }
DATA=$HOME/agent_train_data; GEN=$DATA/r${R}_self; SFT=$DATA/sft_r$R
OUT=$HOME/models/agent-sft-r$R; MERGED=$HOME/models/agent-sft-r$P-merged
mkdir -p "$OUT" "$GEN"; LOG=$OUT/chain.log
EVAL_P=$(ls -d eval_results/sft_r${P}_* | tail -1)
OLLAMA_URL=http://172.24.0.1:11434
BASE=$HOME/models/qwen2.5-3b-instruct
say() { echo "$(date '+%m-%d %H:%M') $*" >> "$LOG"; }
ollama_up() {
  curl -s -m 5 "$OLLAMA_URL/api/version" > /dev/null && return
  /mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe -NoProfile -Command \
    'foreach ($n in "OLLAMA_NUM_PARALLEL","OLLAMA_FLASH_ATTENTION","OLLAMA_KV_CACHE_TYPE","OLLAMA_HOST") { Set-Item -Path "env:$n" -Value ([Environment]::GetEnvironmentVariable($n,"User")) }; Start-Process "$env:LOCALAPPDATA\Programs\Ollama\ollama app.exe"'
  timeout 90 tail -f /dev/null
}
unload_ollama() {   # keep_alive 0 unloads at once; otherwise a model stays on the GPU for 30 min
  for m in $(curl -s -m 10 "$OLLAMA_URL/api/ps" | python3 -c \
      "import json,sys; print(' '.join(x['name'] for x in json.load(sys.stdin).get('models', [])))" 2>/dev/null); do
    curl -s -m 60 "$OLLAMA_URL/api/generate" -d "{\"model\": \"$m\", \"keep_alive\": 0}" > /dev/null
    say "   unloaded $m from Ollama"
  done
}
eval_sets() {   # $1 model, $2 folder, $3 file suffix; a set with a result file is not run again
  for s in heldout3 heldout2 dev heldout4; do
    f=$2/${s}_$3.json; [ -f "$f" ] && continue
    rep=2; [ $s = heldout4 ] && rep=3
    rm -f "${f:?}.partial.jsonl"
    ~/train_venv/bin/python eval_team.py --set $s --modes single team --repeat $rep --model "$1" --out "$f" 2>&1 \
      | grep SUMMARY | sed "s/^/$3 $s /" >> "$LOG"
  done
  rm -f "${2:?}"/*.partial.jsonl
}

if [ ! -f "$SFT/summary.json" ]; then
  if [ ! -f "$MERGED/config.json" ]; then
    say "1. merge round $P"
    ~/train_venv/bin/python train/merge_lora.py --base "$BASE" --adapter "$HOME/models/agent-sft-r$P/final" \
      --out "$MERGED" >> "$LOG" 2>&1 || { say "   merge failed"; exit 1; }
  fi
  ollama_up
  if ! curl -s -m 10 "$OLLAMA_URL/api/tags" | grep -q "\"agent-sft-r$P:"; then
    say "1. import round $P into Ollama"
    train/export_ollama.sh "$MERGED" "agent-sft-r$P" >> "$LOG" 2>&1 || { say "   import failed"; exit 1; }
  fi
  say "2. round $P in Ollama on the development sets and set 4"
  eval_sets "raw:agent-sft-r$P+$MERGED" "$EVAL_P" "r${P}_ollama"
  [ "$GEN_END" = none ] || [ -f "$GEN/end_s" ] || { e=$(date -d "$GEN_END" +%s); [ "$e" -le "$(date +%s)" ] && e=$((e + 86400)); echo $e > "$GEN/end_s"; }
  END_S=$(cat "$GEN/end_s" 2>/dev/null || echo 0)   # 0: generation is skipped
  if [ "$(date +%s)" -lt $((END_S - 300)) ]; then
    say "3. generation with round $P until $(date -d "@$END_S" '+%m-%d %H:%M')"
    MODEL="raw:agent-sft-r$P+$MERGED" WORKERS=3 \
      WEIGHTS=${WEIGHTS:-keep=12,keep_blocked=10,noarea=8,already=10,placeref=12,english=12,two=14,blocked=14,swap=16,both_same=12} \
      train/run_self_train_night.sh "r$P" "$(date -d "@$END_S" +%H:%M)" "$GEN"   # within 24 h of now
  fi
  say "   generation done: $(cat "$GEN"/w*/kept.jsonl 2>/dev/null | wc -l) conversations kept"
  say "4. free the GPU, round-$R data"
  unload_ollama
  dirs=()
  for k in $(seq "$R" -1 3); do
    for d in "$DATA/r${k}_self"/w*/; do [ -f "$d/kept.jsonl" ] && dirs+=("$d"); done
  done
  ~/train_venv/bin/python train/prepare_sft.py --data "${dirs[@]}" "$DATA/r2_placeref" "$DATA/round2" "$DATA" \
    --out "$SFT" --mistakes mask --max-per-task 4 --tokenizer "$BASE" \
    >> "$LOG" 2>&1 || { say "   prepare failed"; exit 1; }   # summary.json is written last
fi

if [ ! -f "$OUT/final/adapter_config.json" ]; then
  unload_ollama
  RESUME=(); ls -d "$OUT"/checkpoint-* > /dev/null 2>&1 && RESUME=(--resume)
  [ -f "$OUT/epochs" ] || echo "${EPOCHS:-2}" > "$OUT/epochs"
  say "5. training, $(cat "$OUT/epochs") pass(es) ${RESUME[*]}"
  ~/train_venv/bin/python train/train_sft.py --base "$BASE" --data "$SFT" \
    --out "$OUT" --max-len 6144 --epochs "$(cat "$OUT/epochs")" --save-steps 50 "${RESUME[@]}" >> "$OUT/train.out" 2>&1 || { say "   training failed"; exit 1; }
  say "   $(grep DONE "$OUT/train.out" | tail -1)"
fi

[ -f "$OUT/eval_dir" ] || echo "eval_results/sft_r${R}_$(date +%Y-%m-%d)" > "$OUT/eval_dir"   # same after a restart
EVAL=$(cat "$OUT/eval_dir")
say "6. evaluation of round $R"
mkdir -p "$EVAL"; cp "$OUT/train_log.json" "$EVAL/"
eval_sets "hf:$BASE+$OUT/final" "$EVAL" "r$R"
say "7. round $R in Ollama (speed, and the model the next round starts from)"
M=$HOME/models/agent-sft-r$R-merged
[ -f "$M/config.json" ] || ~/train_venv/bin/python train/merge_lora.py --base "$BASE" --adapter "$OUT/final" \
  --out "$M" >> "$LOG" 2>&1 || { say "   merge failed"; exit 1; }
ollama_up
curl -s -m 10 "$OLLAMA_URL/api/tags" | grep -q "\"agent-sft-r$R:" || \
  train/export_ollama.sh "$M" "agent-sft-r$R" >> "$LOG" 2>&1 || { say "   import failed"; exit 1; }
eval_sets "raw:agent-sft-r$R+$M" "$EVAL" "r${R}_ollama"
unload_ollama
say "all done"
