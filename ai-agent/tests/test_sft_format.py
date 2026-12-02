"""Fine-tuning format (train/sft_format.py): what the model learns and how its replies are read."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))
from sft_format import assistant_spans, parse_reply, to_hf  # noqa: E402


def test_to_hf_keeps_tool_calls_and_results():
    msgs, tools = to_hf([{"role": "system", "content": "s"}, {"role": "user", "content": "把杯子放到右邊"},
                         {"role": "assistant", "tool_calls": [{"id": "c1", "name": "predict_move",
                                                               "arguments": {"object": "cup", "area": "right"}}]},
                         {"role": "tool", "content": "{}", "tool_call_id": "c1", "name": "predict_move"},
                         {"role": "assistant", "content": "好了"}], [{"name": "predict_move", "parameters": {}}])
    assert msgs[2] == {"role": "assistant", "content": "", "tool_calls": [
        {"type": "function", "function": {"name": "predict_move", "arguments": {"object": "cup", "area": "right"}}}]}
    assert msgs[3]["role"] == "tool" and msgs[4]["content"] == "好了"
    assert tools == [{"type": "function", "function": {"name": "predict_move", "parameters": {}}}]


def test_parse_reply_reads_tool_calls_and_text():
    text = ('先看一下。\n<tool_call>\n{"name": "observe_table", "arguments": {}}\n</tool_call>\n'
            '<tool_call>\n{"name": "move_object", "arguments": "{\\"object\\": \\"cup\\", \\"area\\": \\"left\\"}"}\n'
            '</tool_call><|im_end|>')
    content, calls = parse_reply(text)
    assert content == "先看一下。"
    assert calls == [("observe_table", {}), ("move_object", {"object": "cup", "area": "left"})]
    assert parse_reply("<tool_call>{broken</tool_call>杯子在右邊<|im_end|>") == ("杯子在右邊", [])


def test_loss_is_on_assistant_replies_only():
    text = ("<|im_start|>system\ns<|im_end|>\n<|im_start|>user\nq<|im_end|>\n"
            "<|im_start|>assistant\nA1<|im_end|>\n<|im_start|>user\n<tool_response>r</tool_response><|im_end|>\n"
            "<|im_start|>assistant\nA2<|im_end|>\n")
    assert [text[a:b] for a, b in assistant_spans(text)] == ["A1<|im_end|>", "A2<|im_end|>"]
