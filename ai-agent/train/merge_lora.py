#!/usr/bin/env python3
"""Merge a LoRA adapter into its base model (on the CPU) for Ollama import.

  ~/train_venv/bin/python train/merge_lora.py --base ~/models/qwen2.5-3b-instruct \
      --adapter ~/models/agent-sft-r2/final --out ~/models/agent-sft-r2-merged
Runs on the CPU in bf16 (about 7 GB of RAM for a 3B model), so it can run while the
GPU is busy. The merged folder is a normal Hugging Face model; `ollama create`
turns it into a quantised model (train/export_ollama.sh).
"""
import argparse
import time
from pathlib import Path

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--base", required=True)
    p.add_argument("--adapter", required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args()
    base, adapter, out = (Path(x).expanduser() for x in (a.base, a.adapter, a.out))
    t0 = time.time()
    model = AutoModelForCausalLM.from_pretrained(base, torch_dtype=torch.bfloat16, device_map={"": "cpu"})
    model = PeftModel.from_pretrained(model, adapter).merge_and_unload()
    model.save_pretrained(out, safe_serialization=True)
    AutoTokenizer.from_pretrained(adapter if (adapter / "tokenizer_config.json").exists() else base).save_pretrained(out)
    print(f"merged into {out} in {time.time() - t0:.0f} s", flush=True)


if __name__ == "__main__":
    main()
