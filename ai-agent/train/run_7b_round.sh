#!/bin/bash
# Qwen2.5-7B on an existing round's data (user's choice, 2026-12-13): rounds 5-7 of the 3B model
# made no clear progress (docs/three_agents_results.md sections 25-26).
#   1. fine-tuning with --keep-bf16 (the 8 GB card), checkpoint every 50 steps
#   2. evaluation in Hugging Face form (4-bit): development sets and sealed set 4
#   3. merge one file at a time (15 GB of bf16 weights do not fit WSL's memory at once), Ollama
#      import in 5-bit (q8_0 is 8.1 GB, more than the card; 4-bit lost 5 development items,
#      docs/three_agents_results.md section 27) and the same evaluation in Ollama
#   EPOCHS=1 setsid nohup train/run_7b_round.sh 7b-r1 sft_r7 > /dev/null 2>&1 &
# With PREV and GEN_END, a step 0 first makes new data with round PREV in Ollama until GEN_END
# (GEN_MODEL names it there, default agent-sft-PREV; CATEGORIES and WEIGHTS steer the commands),
# then builds DATA from it and the earlier rounds' data with the current rules (2026-12-15):
#   EPOCHS=1 GEN_MODEL=agent-sft-7b-r1-q5 CATEGORIES="list_where where swap both_same" \
#     setsid nohup train/run_7b_round.sh 7b-r2 sft_7b_r2 7b-r1 03:00 > /dev/null 2>&1 &
# GEN_END none: no new data, only the earlier rounds' data built again with the current rules.
# VEHICLE=v1_vehicle adds the self-driving vehicle (2026-12-27): its conversations in that folder of
# ~/agent_train_data (made by train/run_vehicle_gen.sh) go into DATA first, and every evaluation also
# runs the vehicle's eight sets. More than one folder: "v2_vehicle v1_vehicle", newest first. Saved on the first start like EPOCHS. Arm and vehicle together:
#   EPOCHS=1 VEHICLE=v1_vehicle setsid nohup train/run_7b_round.sh 7b-r6 sft_7b_r6 7b-r5 none > /dev/null 2>&1 &
# STOP_AFTER=data stops once the data is built; the same command without it then trains.
# STOP_AFTER=hf stops after the Hugging Face evaluation, before the merge and Ollama (a merge cut
# off half-way would be taken as done on the next start).
# After a stop the same command continues where it stopped; EPOCHS and the generation end time
# are saved on the first start.
cd "$(dirname "$0")/.." || exit 1
NAME=$1; DATA=$HOME/agent_train_data/$2; PREV=$3; GEN_END=$4
[ -n "$NAME" ] && { [ -f "$DATA/train.jsonl" ] || [ -n "$GEN_END" ]; } || {
  echo "usage: $0 NAME DATA_DIR_NAME [PREV GEN_END] (e.g. 7b-r1 sft_r7, or 7b-r2 sft_7b_r2 7b-r1 03:00)"; exit 1; }
BASE=$HOME/models/qwen2.5-7b-instruct; OUT=$HOME/models/agent-sft-$NAME
mkdir -p "$OUT"; LOG=$OUT/chain.log
OLLAMA_URL=http://172.24.0.1:11434
[ -n "$VEHICLE" ] && [ ! -f "$OUT/vehicle" ] && echo "$VEHICLE" > "$OUT/vehicle"
VEHICLE=$(cat "$OUT/vehicle" 2>/dev/null)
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
  local sets="heldout3 heldout2 dev heldout4 reach"
  # the user's set 5 once it has cases and passes its shape check (only totals reach the log)
  python3 check_set5.py 2>/dev/null | grep -q '^set 5: [1-9][0-9]* cases.*no problems' && sets="$sets heldout5"
  for s in $sets; do
    f=$2/${s}_$3.json; [ -f "$f" ] && continue
    rep=2; [[ $s = heldout4 || $s = reach || $s = heldout5 ]] && rep=3
    rm -f "${f:?}.partial.jsonl"
    ~/train_venv/bin/python eval_team.py --set $s --modes single team --repeat $rep --model "$1" --out "$f" 2>&1 \
      | grep SUMMARY | sed "s/^/$3 $s /" >> "$LOG"
  done
  rm -f "${2:?}"/*.partial.jsonl
  f=$2/vehicle_$3.json
  [ -z "$VEHICLE" ] || [ -f "$f" ] || ~/train_venv/bin/python eval_vehicle.py --repeat 3 --model "$1" --out "$f" 2>&1 \
    | grep SUMMARY | sed "s/^/$3 vehicle /" >> "$LOG"
}

if [ -n "$GEN_END" ] && [ ! -f "$DATA/summary.json" ]; then   # summary.json is written last
  ROOT=$HOME/agent_train_data; GEN=$ROOT/${NAME}_self; mkdir -p "$GEN"
  [ "$GEN_END" = none ] || [ -f "$GEN/end_s" ] || { e=$(date -d "$GEN_END" +%s); [ "$e" -le "$(date +%s)" ] && e=$((e + 86400)); echo $e > "$GEN/end_s"; }
  END_S=$(cat "$GEN/end_s" 2>/dev/null || echo 0)   # 0: no generation
  if [ "$(date +%s)" -lt $((END_S - 300)) ]; then
    GEN_MODEL=${GEN_MODEL:-agent-sft-$PREV}
    ollama_up
    curl -s -m 10 "$OLLAMA_URL/api/tags" | grep -q "\"$GEN_MODEL:" || { say "   $GEN_MODEL is not in Ollama"; exit 1; }
    say "0. generation with $GEN_MODEL until $(date -d "@$END_S" '+%m-%d %H:%M') (${CATEGORIES:-all kinds})"
    MODEL="raw:$GEN_MODEL+$HOME/models/agent-sft-$PREV-merged" WORKERS=${WORKERS:-3} CATEGORIES=$CATEGORIES \
      WEIGHTS=${WEIGHTS:-list_where=10,where=6,swap=10,both_same=10} \
      train/run_self_train_night.sh "$PREV" "$(date -d "@$END_S" +%H:%M)" "$GEN"
  fi
  say "   generation done: $(cat "$GEN"/w*/kept.jsonl 2>/dev/null | wc -l) conversations kept"
  unload_ollama
  dirs=()   # newest first: the cap of 4 per command keeps the first ones
  if [ -n "$VEHICLE" ]; then
    for v in $VEHICLE; do
      for d in "$ROOT/$v"/w*/; do [ -f "$d/kept.jsonl" ] && dirs+=("$d"); done
    done
    [ ${#dirs[@]} -gt 0 ] || { say "   no vehicle data in $ROOT/$VEHICLE"; exit 1; }
  fi
  for d in "$GEN"/w*/; do [ -f "$d/kept.jsonl" ] && dirs+=("$d"); done
  for g in $(ls -d "$ROOT"/7b-r*_self 2>/dev/null | sort -rV); do   # earlier 7B rounds, newest first
    [ "$g" = "$GEN" ] && continue
    for d in "$g"/w*/; do [ -f "$d/kept.jsonl" ] && dirs+=("$d"); done
  done
  for k in 7 6 5 4 3; do
    for d in "$ROOT/r${k}_self"/w*/; do [ -f "$d/kept.jsonl" ] && dirs+=("$d"); done
  done
  say "   building $2 from ${#dirs[@]} folders"
  ~/train_venv/bin/python train/prepare_sft.py --data "${dirs[@]}" "$ROOT/r2_placeref" "$ROOT/round2" "$ROOT" \
    --out "$DATA" --mistakes mask --max-per-task 4 --tokenizer "$BASE" >> "$LOG" 2>&1 || { say "   prepare failed"; exit 1; }
fi
[ "$STOP_AFTER" = data ] && { say "   data ready ($(wc -l < "$DATA/train.jsonl") training conversations), stopping before training (STOP_AFTER=data)"; exit 0; }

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
[ "$STOP_AFTER" = hf ] && { say "   stopping before Ollama (STOP_AFTER=hf)"; exit 0; }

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
