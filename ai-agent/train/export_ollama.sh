#!/bin/bash
# Merged model (train/merge_lora.py) -> 8-bit GGUF (llama.cpp converter) -> Ollama model,
# for fast self-training and a fair speed comparison with Llama. Prompt it with
# --model raw:NAME+MERGED_DIR (robot_agent/raw_chat.py), so the format is the training one.
#   train/export_ollama.sh ~/models/agent-sft-r1-merged agent-sft-r1
# Ollama 0.40 cannot import Qwen2 safetensors (only MLX architectures) and cannot quantise
# GGUF at create time, so the converter writes q8_0 directly (3.3 GB for 3B, 2026-12-03).
# Needs ~/llama.cpp (git clone) and the Windows Ollama app running.
# QUANT=q4_K_M (7B, whose q8_0 is 8.1 GB and does not fit the 8 GB card, 2026-12-15): the
# converter writes f16 and llama.cpp's llama-quantize makes the 4-bit file (Ollama 0.40.18
# refuses --quantize for GGUF). Build it once, CPU only, with the user's approval (12-15):
#   cmake -B build -DGGML_CUDA=OFF -DLLAMA_CURL=OFF -DBUILD_SHARED_LIBS=OFF && cmake --build build --target llama-quantize -j 12
# Files that already exist are not made again.
set -e
SRC=$(realpath "$1"); NAME=$2
OUTTYPE=q8_0; [ -n "$QUANT" ] && OUTTYPE=f16
GGUF=$HOME/models/$NAME.$OUTTYPE.gguf
OLLAMA=/mnt/c/Users/Microsoft/AppData/Local/Programs/Ollama/ollama.exe
# Qwen2.5 has no tokenizer.model: the converter imports sentencepiece only to find that
# out, then uses the BPE vocabulary. A placeholder module avoids installing it.
STUB=$(mktemp -d)
mkdir "$STUB/sentencepiece" && echo "class SentencePieceProcessor: pass" > "$STUB/sentencepiece/__init__.py"
DIR=$(mktemp -d /mnt/c/Users/Microsoft/AppData/Local/Temp/ollama_import.XXXX)   # Ollama reads it from C:
trap 'rm -rf "${STUB:?}" "${DIR:?}"' EXIT
[ -f "$GGUF" ] || CUDA_VISIBLE_DEVICES="" PYTHONPATH=$STUB ~/train_venv/bin/python ~/llama.cpp/convert_hf_to_gguf.py \
  "$SRC" --outtype "$OUTTYPE" --outfile "$GGUF" 2>&1 | grep -iE "error|Traceback" || true
if [ -n "$QUANT" ]; then
  Q=$HOME/models/$NAME.$QUANT.gguf
  [ -f "$Q" ] || ~/llama.cpp/build/bin/llama-quantize "$GGUF" "$Q" "$QUANT" 12 2>&1 | grep -E "quant size|error" || true
  [ -f "$Q" ] || { echo "llama-quantize made no $Q"; exit 1; }
  GGUF=$Q
fi
cp "$GGUF" "$DIR/"
printf 'FROM ./%s\nPARAMETER num_ctx 8192\n' "$(basename "$GGUF")" > "$DIR/Modelfile"
(cd "$DIR" && "$OLLAMA" create "$NAME" -f Modelfile)
"$OLLAMA" list | grep "$NAME"
