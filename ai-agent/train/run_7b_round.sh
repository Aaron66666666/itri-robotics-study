#!/bin/bash
# Qwen2.5-7B on an existing round's data (user's choice, 2026-12-13): rounds 5-7 of the 3B model
# made no clear progress (docs/three_agents_results.md sections 25-26).
#   1. fine-tuning with --keep-bf16 (the 8 GB card), checkpoint every 50 steps
#   2. evaluation in Hugging Face form (4-bit): development sets and sealed set 4
#   3. merge one file at a time (15 GB of bf16 weights do not fit WSL's memory at once), Ollama
#      import in 5-bit (q8_0 is 8.1 GB, more than the card; 4-bit lost 5 development items,
#      docs/three_agents_results.md section 27) and the same evaluation in Ollama
#   EPOCHS=1 setsid nohup train/run_7b_round.sh 7b-r1 sft_r7 > /dev/null 2>&1 &
# After a stop the same command continues where it stopped; EPOCHS is saved on the first start.
cd "$(dirname "$0")/.." || exit 1
NAME=$1; DATA=$HOME/agent_train_data/$2
[ -n "$NAME" ] && [ -f "$DATA/train.jsonl" ] || { echo "usage: $0 NAME DATA_DIR_NAME (e.g. 7b-r1 sft_r7)"; exit 1; }
BASE=$HOME/models/qwen2.5-7b-instruct; OUT=$HOME/models/agent-sft-$NAME
mkdir -p "$OUT"; LOG=$OUT/chain.log
OLLAMA_URL=http://172.24.0.1:11434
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

if [ ! -f "$OUT/final/adapter_config.json" ]; then
  unload_ollama
  RESUME=(); ls -d "$OUT"/checkpoint-* > /dev/null 2>&1 && RESUME=(--resume)
  [ -f "$OUT/epochs" ] || echo "${EPOCHS:-1}" > "$OUT/epochs"
  say "1. training 7B on $2, $(cat "$OUT/epochs") pass(es) ${RESUME[*]}"
  ~/train_venv/bin/python train/train_sft.py --base "$BASE" --data "$DATA" --out "$OUT" --keep-bf16 \
    --max-len 6144 --epochs "$(cat "$OUT/epochs")" --save-steps 50 "${RESUME[@]}" >> "$OUT/train.out" 2>&1 \
    || { say "   training failed"; exit 1; }
  say "   $(grep DONE "$OUT/train.out" | tail -1)"
fi

[ -f "$OUT/eval_dir" ] || echo "eval_results/sft_${NAME}_$(date +%Y-%m-%d)" > "$OUT/eval_dir"   # same after a restart
EVAL=$(cat "$OUT/eval_dir")
say "2. evaluation of $NAME (Hugging Face, 4-bit)"
mkdir -p "$EVAL"; cp "$OUT/train_log.json" "$EVAL/"
unload_ollama
eval_sets "hf:$BASE+$OUT/final" "$EVAL" "$NAME"
say "hf done"

say "3. $NAME in Ollama (q5_K_M)"
M=$HOME/models/agent-sft-$NAME-merged
[ -f "$M/config.json" ] || ~/train_venv/bin/python train/merge_lora.py --base "$BASE" --adapter "$OUT/final" \
  --out "$M" --by-shard >> "$LOG" 2>&1 || { say "   merge failed"; exit 1; }
ollama_up
curl -s -m 10 "$OLLAMA_URL/api/tags" | grep -q "\"agent-sft-$NAME:" || \
  QUANT=q5_K_M train/export_ollama.sh "$M" "agent-sft-$NAME" >> "$LOG" 2>&1 || { say "   import failed"; exit 1; }
eval_sets "raw:agent-sft-$NAME+$M" "$EVAL" "${NAME}_ollama"
unload_ollama
say "all done"
