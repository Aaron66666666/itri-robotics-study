#!/bin/bash
# Merged model (train/merge_lora.py) -> quantised Ollama model, for fast self-training
# and a fair speed comparison with Llama. Needs the Windows Ollama app running and
# the GPU free of training. Prompt it with --model raw:NAME+MERGED_DIR (raw_chat.py),
# so the prompt format is exactly the training one.
#   train/export_ollama.sh ~/models/agent-sft-r2-merged agent-sft-r2 [int4]
# (Ollama 0.40 imports safetensors with int4, int8, nvfp4, mxfp4 or mxfp8; not q4_K_M.)
set -e
SRC=$(realpath "$1"); NAME=$2; Q=${3:-int4}
OLLAMA=/mnt/c/Users/Microsoft/AppData/Local/Programs/Ollama/ollama.exe
# Ollama runs on Windows: give it a copy on C: rather than a path inside WSL
DIR=$(mktemp -d /mnt/c/Users/Microsoft/AppData/Local/Temp/ollama_import.XXXX)
trap 'rm -rf "${DIR:?}"' EXIT   # the copy is ~6 GB; remove it even when create fails
cp "$SRC"/*.safetensors "$SRC"/*.json "$DIR"/
printf 'FROM %s\nPARAMETER num_ctx 8192\n' "$(wslpath -w "$DIR")" > "$DIR/Modelfile"
if [ "$Q" = none ]; then QARG=(); else QARG=(--quantize "$Q"); fi
"$OLLAMA" create "$NAME" -f "$(wslpath -w "$DIR/Modelfile")" "${QARG[@]}"
"$OLLAMA" list | grep "$NAME"
