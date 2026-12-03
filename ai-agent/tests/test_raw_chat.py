"""Fine-tuned model served by Ollama with the training prompt format (robot_agent/raw_chat.py)."""
from robot_agent import raw_chat
from robot_agent.messages import Message


def test_sends_the_training_format_raw_and_reads_tool_calls(monkeypatch):
    sent = {}

    def fake_http(url, payload, timeout):
        sent.update(url=url, payload=payload)
        return {"response": '<tool_call>\n{"name": "observe_table", "arguments": {}}\n</tool_call>'}

    monkeypatch.setattr(raw_chat, "_http_json", fake_http)
    rendered = []
    model = raw_chat.OllamaRawChat("agent-sft-r1", render=lambda msgs, tools: rendered.append((msgs, tools)) or "PROMPT",
                                   base_url="http://host:11434", temperature=0.7)
    reply = model.chat([Message("system", "s"), Message("user", "把杯子放到右邊")],
                       [{"name": "observe_table", "parameters": {}}])
    assert sent["url"] == "http://host:11434/api/generate"
    p = sent["payload"]
    assert p["prompt"] == "PROMPT" and p["raw"] is True and p["stream"] is False
    assert p["options"]["temperature"] == 0.7 and "<|im_end|>" in p["options"]["stop"]
    assert rendered[0][1] == [{"type": "function", "function": {"name": "observe_table", "parameters": {}}}]
    assert [(c.name, c.arguments) for c in reply.tool_calls] == [("observe_table", {})]
    assert model.name == "raw:agent-sft-r1"
