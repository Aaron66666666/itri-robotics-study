#!/usr/bin/env python3
"""QLoRA fine-tuning of a small model on the kept agent conversations (plan item 6, round 1).

  ~/train_venv/bin/python train/train_sft.py --base ~/models/qwen2.5-3b-instruct --save-steps 50 \
      --data ~/agent_train_data/sft --out ~/models/agent-sft-r1
The loss is on the assistant replies only (tool calls and final answers); the
system prompt, the user's command and tool results are context. Long examples
(> --max-len tokens) are dropped and counted. Saves the LoRA adapter per epoch, or every
--save-steps steps; --resume continues a stopped run from its last checkpoint.
"""
import argparse
import json
import sys
import time
from pathlib import Path

import torch
import torch.nn.functional as F
from datasets import Dataset
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import (AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, Trainer, TrainerCallback,
                          TrainingArguments)

sys.path.insert(0, str(Path(__file__).parent))
from sft_format import trained_spans  # noqa: E402


def encode(tok, ex, max_len):
    text = tok.apply_chat_template(ex["messages"], tools=ex["tools"], tokenize=False)
    enc = tok(text, return_offsets_mapping=True, add_special_tokens=False)
    if len(enc["input_ids"]) > max_len:
        return None
    labels = [-100] * len(enc["input_ids"])
    for a, b in trained_spans(text, ex.get("no_loss", [])):   # masked: refused steps (round 3)
        for i, (s, e) in enumerate(enc["offset_mapping"]):
            if a <= s < b:
                labels[i] = enc["input_ids"][i]
    return {"input_ids": enc["input_ids"], "labels": labels}


def load(tok, path, max_len):
    rows, dropped = [], 0
    for line in open(path):
        r = encode(tok, json.loads(line), max_len)
        if r is None:
            dropped += 1
        else:
            rows.append(r)
    return Dataset.from_list(rows), dropped


def collate(pad_id):
    def fn(batch):
        n = max(len(b["input_ids"]) for b in batch)
        ids = torch.full((len(batch), n), pad_id)
        labels = torch.full((len(batch), n), -100)
        mask = torch.zeros((len(batch), n), dtype=torch.long)
        for i, b in enumerate(batch):
            k = len(b["input_ids"])
            ids[i, :k], labels[i, :k], mask[i, :k] = torch.tensor(b["input_ids"]), torch.tensor(b["labels"]), 1
        return {"input_ids": ids, "labels": labels, "attention_mask": mask}
    return fn


def span_loss(model, inputs, num_items_in_batch=None):
    """Causal-LM loss on the trained tokens only (2026-12-06). The standard path computes the
    logits of all ~152k vocabulary entries at every position in float32, about 1.3 GB for a
    2,000-token conversation; round 5 went past the 8 GB card into shared system memory
    (2.3 GB of it) and every step slowed down. Only the assistant replies are trained (a small
    part of each conversation), so the head runs on those positions alone. The loss is the
    same: the sum over trained tokens divided by their count in the accumulated batch."""
    lm = model.get_base_model() if hasattr(model, "get_base_model") else model
    hidden = lm.model(input_ids=inputs["input_ids"], attention_mask=inputs.get("attention_mask"),
                      use_cache=False).last_hidden_state
    labels = inputs["labels"][:, 1:]          # position t predicts token t + 1
    keep = labels != -100
    logits = lm.lm_head(hidden[:, :-1][keep]).float()
    loss = F.cross_entropy(logits, labels[keep], reduction="sum")
    return loss / (num_items_in_batch if num_items_in_batch is not None else keep.sum().clamp(min=1))


class FreeCachedMemory(TrainerCallback):
    """Give PyTorch's cached GPU memory back after every optimizer step (2026-12-06). The cache
    keeps the high-water mark of the longest conversations; round 5 grew it past the 8 GB card
    and Windows moved 1.9 GB into shared system memory, so steps slowed from 14.8 to 16.9 s.
    After every validation conversation too (2026-12-20): 7B round 3 spilled during validation,
    which went from 0.7 to 17 s each."""

    def on_step_end(self, args, state, control, **kwargs):
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    def on_prediction_step(self, args, state, control, **kwargs):
        self.on_step_end(args, state, control)


def validate_if_missing(trainer):
    """A run stopped during its last validation has its last checkpoint but no validation loss, and
    resuming it has no step left to train: validate then (2026-12-20)."""
    if not any("eval_loss" in h for h in trainer.state.log_history):
        trainer.evaluate()


def prepare_base(model, keep_bf16=False):
    """Freeze the base model for LoRA, with gradient checkpointing. prepare_model_for_kbit_training
    also casts every bf16 weight to float32: for Qwen2.5-7B (untied 152k x 3584 embedding and
    head) that is 4.4 GB, and the 8 GB card spilled 2 GB into system memory (2026-12-13).
    keep_bf16 casts only the small one-dimensional weights (the norms) instead."""
    if not keep_bf16:
        return prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
    for param in model.parameters():
        param.requires_grad = False
        if param.ndim == 1 and param.dtype == torch.bfloat16:
            param.data = param.data.float()
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": True})
    model.enable_input_require_grads()
    return model


class SpanLossTrainer(Trainer):
    def compute_loss(self, model, inputs, return_outputs=False, num_items_in_batch=None):
        loss = span_loss(self.accelerator.unwrap_model(model), inputs, num_items_in_batch)
        return (loss, {"loss": loss}) if return_outputs else loss


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--base", required=True)
    p.add_argument("--data", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--epochs", type=float, default=2)
    p.add_argument("--lr", type=float, default=2e-4)
    p.add_argument("--rank", type=int, default=16)
    p.add_argument("--max-len", type=int, default=4096)
    p.add_argument("--accum", type=int, default=8)
    p.add_argument("--limit", type=int, help="first N training examples only (smoke test)")
    p.add_argument("--save-steps", type=int, default=0,
                   help="also save a checkpoint every N steps, so a stopped run loses little (0 = per epoch)")
    p.add_argument("--resume", action="store_true", help="continue from the last checkpoint in --out")
    p.add_argument("--keep-bf16", action="store_true",
                   help="keep the embedding and head in bf16 (7B on the 8 GB card); the 3B rounds did not")
    a = p.parse_args()
    base, data, out = (Path(x).expanduser() for x in (a.base, a.data, a.out))
    tok = AutoTokenizer.from_pretrained(base)
    train, dropped_t = load(tok, data / "train.jsonl", a.max_len)
    val, dropped_v = load(tok, data / "val.jsonl", a.max_len)
    if a.limit:
        train, val = train.select(range(min(a.limit, len(train)))), val.select(range(min(max(4, a.limit // 10), len(val))))
    print(json.dumps({"train": len(train), "val": len(val), "dropped_too_long": [dropped_t, dropped_v]}), flush=True)
    model = AutoModelForCausalLM.from_pretrained(
        base, device_map={"": 0}, torch_dtype=torch.bfloat16,
        quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                               bnb_4bit_compute_dtype=torch.bfloat16, bnb_4bit_use_double_quant=True))
    model = prepare_base(model, a.keep_bf16)
    model = get_peft_model(model, LoraConfig(r=a.rank, lora_alpha=2 * a.rank, lora_dropout=0.05, task_type="CAUSAL_LM",
                                             target_modules=["q_proj", "k_proj", "v_proj", "o_proj",
                                                             "gate_proj", "up_proj", "down_proj"]))
    model.print_trainable_parameters()
    args = TrainingArguments(output_dir=str(out), num_train_epochs=a.epochs, learning_rate=a.lr,
                             per_device_train_batch_size=1, per_device_eval_batch_size=1,
                             gradient_accumulation_steps=a.accum, lr_scheduler_type="cosine",
                             warmup_steps=max(1, int(0.03 * a.epochs * len(train) / a.accum)),
                             logging_steps=10, eval_strategy="epoch", bf16=True,
                             save_strategy="steps" if a.save_steps else "epoch", save_steps=a.save_steps or 500,
                             gradient_checkpointing=True, report_to=[], remove_unused_columns=False,
                             save_total_limit=2, prediction_loss_only=True)
    t0 = time.time()
    trainer = SpanLossTrainer(model=model, args=args, train_dataset=train, eval_dataset=val,
                      data_collator=collate(tok.pad_token_id or tok.eos_token_id), callbacks=[FreeCachedMemory()])
    trainer.train(resume_from_checkpoint=True if a.resume else None)
    model.save_pretrained(out / "final")
    tok.save_pretrained(out / "final")
    validate_if_missing(trainer)
    log = {"hours": round((time.time() - t0) / 3600, 2), "train": len(train), "val": len(val),
           "dropped_too_long": [dropped_t, dropped_v], "args": vars(a), "history": trainer.state.log_history}
    (out / "train_log.json").write_text(json.dumps(log, indent=1, default=str))
    print("DONE", json.dumps({k: log[k] for k in ("hours", "train", "val")}), flush=True)


if __name__ == "__main__":
    main()
