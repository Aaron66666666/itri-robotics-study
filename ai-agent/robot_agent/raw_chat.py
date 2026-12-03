"""A fine-tuned model served by Ollama, prompted exactly as in training (plan item 6).

Ollama's own chat template for an imported model may differ from the Hugging Face
template the model was trained with (e.g. how several tool results are grouped), so
the prompt is rendered here with the training tokenizer and sent with raw=True; the
reply is read with the same parser as the Hugging Face runner (sft_format.parse_reply).
Rendering needs transformers (run in ~/train_venv): --model raw:OLLAMA_NAME+TOKENIZER_DIR.
"""
from __future__ import annotations

import dataclasses
import json
import re
import sys
import uuid
from pathlib import Path
from typing import Callable

from .llm import ChatModel, ModelError, _http_json, find_ollama
from .messages import Message, ToolCall

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))
from sft_format import parse_reply, to_hf  # noqa: E402

STOP = ["<|im_end|>", "<|endoftext|>"]


def tokenizer_render(tokenizer_dir: str) -> Callable[[list, list | None], str]:
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(str(Path(tokenizer_dir).expanduser()))
    return lambda msgs, tools: tok.apply_chat_template(msgs, tools=tools or None, add_generation_prompt=True,
                                                       tokenize=False)


class OllamaRawChat(ChatModel):
    def __init__(self, model: str, tokenizer_dir: str | None = None, render=None, base_url: str | None = None,
                 temperature: float = 0.0, timeout: float = 300.0, num_ctx: int = 8192, num_predict: int = 2048):
        self.model = model
        self.name = f"raw:{model}"
        self.render = render or tokenizer_render(tokenizer_dir)
        self.base_url = (base_url or find_ollama()).rstrip("/")
        self.temperature = temperature
        self.timeout = timeout
        self.num_ctx = num_ctx
        self.num_predict = num_predict

    def _generate(self, msgs, tools=None) -> str:
        payload = {"model": self.model, "prompt": self.render(msgs, tools), "raw": True, "stream": False,
                   "keep_alive": "30m",
                   "options": {"temperature": self.temperature, "num_ctx": self.num_ctx,
                               "num_predict": self.num_predict, "stop": STOP}}
        try:
            return _http_json(f"{self.base_url}/api/generate", payload, self.timeout).get("response") or ""
        except Exception as exc:  # noqa: BLE001  (timeouts, connection refused)
            raise ModelError(f"Ollama raw request failed: {exc}") from exc

    def chat(self, messages: list[Message], tools: list[dict]) -> Message:
        msgs, hf_tools = to_hf([dataclasses.asdict(m) for m in messages], tools)
        content, calls = parse_reply(self._generate(msgs, hf_tools))
        return Message("assistant", content=content,
                       tool_calls=[ToolCall(f"call_{uuid.uuid4().hex[:8]}", n, a) for n, a in calls])

    def chat_json(self, messages: list[Message], schema: dict) -> dict:
        msgs, _ = to_hf([dataclasses.asdict(m) for m in messages], [])
        m = re.search(r"\{.*\}", self._generate(msgs), re.S)
        if not m:
            raise ModelError("no JSON in the reply")
        return json.loads(m.group(0))
