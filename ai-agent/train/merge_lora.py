#!/usr/bin/env python3
"""Merge a LoRA adapter into its base model (on the CPU) for Ollama import.

  ~/train_venv/bin/python train/merge_lora.py --base ~/models/qwen2.5-3b-instruct \
      --adapter ~/models/agent-sft-r2/final --out ~/models/agent-sft-r2-merged
Runs on the CPU in bf16 (about 7 GB of RAM for a 3B model), so it can run while the
GPU is busy. The merged folder is a normal Hugging Face model; `ollama create`
turns it into a quantised model (train/export_ollama.sh).
--by-shard merges one safetensors file at a time (about 4 GB of RAM instead of 15 GB for 7B,
which does not fit in WSL's 15 GB); tests/test_merge_lora.py checks it gives PEFT's weights.
"""
import argparse
import json
import shutil
import time
from pathlib import Path

import torch
from safetensors import safe_open
from safetensors.torch import load_file, save_file
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer


def merge_by_shard(base, adapter, out):
    """Add scaling * B @ A to each target weight, file by file, as PEFT's (non-safe) merge does:
    the delta in float32, added in place to the bf16 weight."""
    base, adapter, out = Path(base), Path(adapter), Path(out)
    cfg = json.loads((adapter / "adapter_config.json").read_text())
    unsupported = {k: cfg.get(k) for k in ("use_dora", "fan_in_fan_out", "modules_to_save", "rank_pattern",
                                            "alpha_pattern", "trainable_token_indices") if cfg.get(k)}
    if unsupported or cfg.get("bias", "none") != "none":
        raise ValueError(f"adapter settings this merge does not handle: {unsupported or cfg['bias']}")
    scaling = cfg["lora_alpha"] / (cfg["r"] ** 0.5 if cfg.get("use_rslora") else cfg["r"])
    lora = {}
    with safe_open(adapter / "adapter_model.safetensors", "pt") as f:
        for k in f.keys():
            name, part = k.removeprefix("base_model.model.").rsplit(".lora_", 1)
            lora.setdefault(name + ".weight", {})[part.split(".")[0]] = f.get_tensor(k).float()
    shards = sorted(base.glob("model-*.safetensors")) or [base / "model.safetensors"]
    out.mkdir(parents=True, exist_ok=True)
    done = set()
    for shard in shards:
        weights = load_file(shard)
        for name in weights.keys() & lora.keys():
            weights[name] += (lora[name]["B"] @ lora[name]["A"]).mul_(scaling)
            done.add(name)
        save_file(weights, out / shard.name, metadata={"format": "pt"})
        del weights
    if lora.keys() - done:
        raise ValueError(f"adapter weights not in the base model: {sorted(lora.keys() - done)[:3]}")
    for name in ("config.json", "generation_config.json", "model.safetensors.index.json"):
        if (base / name).exists():   # the tokenizer is saved from the adapter by main()
            shutil.copy(base / name, out / name)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--base", required=True)
    p.add_argument("--adapter", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--by-shard", action="store_true", help="one safetensors file at a time (7B)")
    a = p.parse_args()
    base, adapter, out = (Path(x).expanduser() for x in (a.base, a.adapter, a.out))
    t0 = time.time()
    if a.by_shard:
        merge_by_shard(base, adapter, out)
    else:
        model = AutoModelForCausalLM.from_pretrained(base, torch_dtype=torch.bfloat16, device_map={"": "cpu"})
        model = PeftModel.from_pretrained(model, adapter).merge_and_unload()
        model.save_pretrained(out, safe_serialization=True)
    AutoTokenizer.from_pretrained(adapter if (adapter / "tokenizer_config.json").exists() else base).save_pretrained(out)
    print(f"merged into {out} in {time.time() - t0:.0f} s", flush=True)


if __name__ == "__main__":
    main()
