"""Conversation format shared by fine-tuning and the fine-tuned model at run time (plan item 6).

Our agents keep neutral messages (robot_agent.messages): role, content,
tool_calls [{id, name, arguments}], tool_call_id, name. Qwen2.5's chat template
renders tool calls as <tool_call>{"name": ..., "arguments": ...}</tool_call>.
"""
import json
import re

TOOL_CALL = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)
BLOCK = re.compile(r"<tool_call>.*?(</tool_call>|$)", re.S)   # also a broken or cut-off call


def to_hf(messages, tools):
    """Neutral messages (dicts) and tool schemas -> chat-template messages and tools."""
    out = []
    for m in messages:
        role = m["role"]
        if role == "assistant":
            item = {"role": "assistant", "content": m.get("content") or ""}
            if m.get("tool_calls"):
                item["tool_calls"] = [{"type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}}
                                      for c in m["tool_calls"]]
            out.append(item)
        elif role == "tool":
            out.append({"role": "tool", "content": m.get("content") or "", "name": m.get("name")})
        else:
            out.append({"role": role, "content": m.get("content") or ""})
    return out, [{"type": "function", "function": t} for t in tools]


def parse_reply(text):
    """A Qwen2.5 reply -> (content, [(tool name, arguments)])."""
    calls = []
    for m in TOOL_CALL.finditer(text):
        try:
            d = json.loads(m.group(1))
            args = d.get("arguments", {})
            if isinstance(args, str):
                args = json.loads(args)
            calls.append((d["name"], args))
        except (ValueError, KeyError, TypeError):
            continue
    content = BLOCK.sub("", text)
    for tag in ("<|im_end|>", "<|endoftext|>"):
        content = content.replace(tag, "")
    return content.strip(), calls


def assistant_spans(text):
    """Character spans of the assistant replies in a rendered chat: the loss is on these only."""
    spans, start, end, i = [], "<|im_start|>assistant\n", "<|im_end|>", 0
    while True:
        a = text.find(start, i)
        if a < 0:
            return spans
        b = text.find(end, a)
        if b < 0:
            return spans
        spans.append((a + len(start), b + len(end)))
        i = b


def trained_spans(text, no_loss=()):
    """assistant_spans without the replies numbered in no_loss (0 = first assistant reply)."""
    skip = set(no_loss)
    return [s for k, s in enumerate(assistant_spans(text)) if k not in skip]
