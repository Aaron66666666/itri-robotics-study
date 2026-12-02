"""A fine-tuned Hugging Face model (base + LoRA adapter) as a ChatModel (plan item 6).

Runs in ~/train_venv (torch, transformers, peft); used by the evaluation scripts
with --model hf:BASE or hf:BASE+ADAPTER. 4-bit, greedy decoding.
"""
from __future__ import annotations

import dataclasses
import json
import re
import sys
import uuid
from pathlib import Path

from .llm import ChatModel, ModelError
from .messages import Message, ToolCall

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))
from sft_format import parse_reply, to_hf  # noqa: E402


class HFChat(ChatModel):
    def __init__(self, spec: str, max_new_tokens: int = 1024, temperature: float = 0.0):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
        base, _, adapter = spec.partition("+")
        base = str(Path(base).expanduser())
        self.name = f"hf:{Path(base).name}" + (f"+{Path(adapter).name}" if adapter else "")
        self.tok = AutoTokenizer.from_pretrained(base)
        model = AutoModelForCausalLM.from_pretrained(
            base, device_map={"": 0}, torch_dtype=torch.bfloat16,
            quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                                   bnb_4bit_compute_dtype=torch.bfloat16))
        if adapter:
            from peft import PeftModel
            model = PeftModel.from_pretrained(model, str(Path(adapter).expanduser()))
        self.model = model.eval()
        self.max_new_tokens = max_new_tokens
        self.temperature = temperature   # 0: greedy
        self.torch = torch

    def _generate(self, msgs, tools=None) -> str:
        # Render the text first (as in training): in transformers 5 apply_chat_template
        # with return_tensors gives a dict, not the ids.
        text = self.tok.apply_chat_template(msgs, tools=tools, add_generation_prompt=True, tokenize=False)
        enc = self.tok(text, return_tensors="pt", add_special_tokens=False).to(self.model.device)
        with self.torch.no_grad():
            sampling = ({"do_sample": True, "temperature": self.temperature, "top_p": 0.95}
                        if self.temperature > 0 else {"do_sample": False})
            out = self.model.generate(**enc, max_new_tokens=self.max_new_tokens, pad_token_id=self.tok.eos_token_id,
                                      **sampling)
        return self.tok.decode(out[0, enc["input_ids"].shape[1]:], skip_special_tokens=False)

    def chat(self, messages: list[Message], tools: list[dict]) -> Message:
        msgs, hf_tools = to_hf([dataclasses.asdict(m) for m in messages], tools)
        try:
            text = self._generate(msgs, hf_tools)
        except Exception as exc:  # noqa: BLE001  (CUDA out of memory and the like)
            raise ModelError(f"HF generate failed: {exc}") from exc
        content, calls = parse_reply(text)
        return Message("assistant", content=content,
                       tool_calls=[ToolCall(f"call_{uuid.uuid4().hex[:8]}", n, a) for n, a in calls])

    def chat_json(self, messages: list[Message], schema: dict) -> dict:
        msgs, _ = to_hf([dataclasses.asdict(m) for m in messages], [])
        text = self._generate(msgs)
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise ModelError("no JSON in the reply")
        return json.loads(m.group(0))
