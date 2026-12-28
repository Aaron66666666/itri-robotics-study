#!/bin/bash
# Vehicle training data (docs/plan_vehicle.md, stage 1): several generators share the model in Ollama
# until TARGET conversations that pass today's rules are there. Stop it at any time (kill the process group); the same command
# goes on from what is there, every chunk with a new seed.
# ONLY="ban stop" makes only these kinds of command.
#   MODEL_NAME=agent-sft-7b-r5 setsid nohup train/run_vehicle_gen.sh v1_vehicle 3000 > /dev/null 2>&1 &
cd "$(dirname "$0")/.." || exit 1
OUT=$HOME/agent_train_data/$1; TARGET=$2; WORKERS=${WORKERS:-3}; CHUNK=${CHUNK:-60}
[ -n "$1" ] && [ "${TARGET:-0}" -gt 0 ] || { echo "usage: $0 OUT_NAME TARGET"; exit 1; }
NAME=${MODEL_NAME:-agent-sft-7b-r5}; MODEL=raw:$NAME+$HOME/models/$NAME-merged
OLLAMA_URL=${OLLAMA_URL:-http://172.24.0.1:11434}
mkdir -p "$OUT"; LOG=$OUT/chain.log
say() { echo "$(date '+%m-%d %H:%M') $*" >> "$LOG"; }
kept() { python3 tools/gen_vehicle_data.py --count "$OUT"; }   # only what passes today's rules
seed() {   # the next unused number, one worker at a time
  ( flock 9; n=$(( $(cat "$OUT/seed" 2>/dev/null || echo 100) + 1 )); echo $n > "$OUT/seed"; echo $n ) 9> "$OUT/seed.lock"
}
worker() {
  local fails=0
  while [ "$(kept)" -lt "$TARGET" ]; do
    if ~/train_venv/bin/python tools/gen_vehicle_data.py --out "$OUT/w$1" --seed "$(seed)" --model "$MODEL" \
        --max-cases "$CHUNK" ${ONLY:+--only $ONLY} >> "$OUT/w$1.log" 2>&1; then fails=0; else fails=$((fails + 1)); fi
    [ $fails -gt 0 ] && say "   worker $1: a chunk failed ($fails in a row): $(tail -1 "$OUT/w$1.log" | cut -c1-150)"
    [ $fails -ge 5 ] && { say "   worker $1 gave up"; return 1; }
    [ $fails -gt 0 ] && timeout 30 tail -f /dev/null
  done
}
curl -s -m 10 "$OLLAMA_URL/api/tags" | grep -q "\"$NAME:" || { say "$NAME is not in Ollama, or Ollama is not running"; exit 1; }
say "generation with $NAME until $TARGET are kept (now $(kept)), $WORKERS workers"
for w in $(seq 1 "$WORKERS"); do worker "$w" & done
wait
curl -s -m 60 "$OLLAMA_URL/api/generate" -d "{\"model\": \"$NAME\", \"keep_alive\": 0}" > /dev/null
[ "$(kept)" -ge "$TARGET" ] && say "generation done: $(kept) kept" || say "generation ended early: $(kept) kept"
