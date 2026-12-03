#!/bin/bash
# Merged model (train/merge_lora.py) -> 8-bit GGUF (llama.cpp converter) -> Ollama model,
# for fast self-training and a fair speed comparison with Llama. Prompt it with
# --model raw:NAME+MERGED_DIR (robot_agent/raw_chat.py), so the format is the training one.
#   train/export_ollama.sh ~/models/agent-sft-r1-merged agent-sft-r1
# Ollama 0.40 cannot import Qwen2 safetensors (only MLX architectures) and cannot quantise
# GGUF at create time, so the converter writes q8_0 directly (3.3 GB for 3B, 2026-12-03).
# Needs ~/llama.cpp (git clone, no build) and the Windows Ollama app running.
set -e
SRC=$(realpath "$1"); NAME=$2
GGUF=$HOME/models/$NAME.q8_0.gguf
OLLAMA=/mnt/c/Users/Microsoft/AppData/Local/Programs/Ollama/ollama.exe
# Qwen2.5 has no tokenizer.model: the converter imports sentencepiece only to find that
# out, then uses the BPE vocabulary. A placeholder module avoids installing it.
STUB=$(mktemp -d)
mkdir "$STUB/sentencepiece" && echo "class SentencePieceProcessor: pass" > "$STUB/sentencepiece/__init__.py"
DIR=$(mktemp -d /mnt/c/Users/Microsoft/AppData/Local/Temp/ollama_import.XXXX)   # Ollama reads it from C:
trap 'rm -rf "${STUB:?}" "${DIR:?}"' EXIT
CUDA_VISIBLE_DEVICES="" PYTHONPATH=$STUB ~/train_venv/bin/python ~/llama.cpp/convert_hf_to_gguf.py "$SRC" \
  --outtype q8_0 --outfile "$GGUF" 2>&1 | grep -iE "error|Traceback" || true
cp "$GGUF" "$DIR/"
printf 'FROM ./%s\nPARAMETER num_ctx 8192\n' "$(basename "$GGUF")" > "$DIR/Modelfile"
(cd "$DIR" && "$OLLAMA" create "$NAME" -f Modelfile)
"$OLLAMA" list | grep "$NAME"
