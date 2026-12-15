"""merge_lora --by-shard: the same weights as PEFT's merge, one safetensors file at a time, so a 7B
model (15 GB of bf16 weights) can be merged in WSL's 15 GB of memory (2026-12-15).
Needs torch, transformers and peft (~/train_venv); skipped elsewhere."""
import json
import sys
from pathlib import Path

import pytest

torch = pytest.importorskip("torch")
transformers = pytest.importorskip("transformers")
peft = pytest.importorskip("peft")
from safetensors.torch import load_file  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))
import merge_lora  # noqa: E402

TARGETS = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]


def test_merging_shard_by_shard_gives_the_peft_weights(tmp_path):
    torch.manual_seed(0)
    cfg = transformers.Qwen2Config(vocab_size=300, hidden_size=32, intermediate_size=64, num_hidden_layers=2,
                                   num_attention_heads=4, num_key_value_heads=2, tie_word_embeddings=False)
    base = transformers.Qwen2ForCausalLM(cfg).to(torch.bfloat16)
    base.save_pretrained(tmp_path / "base", max_shard_size="40KB")
    assert len(list((tmp_path / "base").glob("model-*.safetensors"))) > 1
    lora = peft.get_peft_model(base, peft.LoraConfig(r=4, lora_alpha=8, target_modules=TARGETS,
                                                     init_lora_weights=False))   # B is not zero
    lora.save_pretrained(tmp_path / "adapter")
    want = {k: v.clone() for k, v in lora.merge_and_unload().state_dict().items()}

    merge_lora.merge_by_shard(tmp_path / "base", tmp_path / "adapter", tmp_path / "out")

    got = {}
    for f in sorted((tmp_path / "out").glob("model-*.safetensors")):
        got.update(load_file(f))
    assert set(got) == set(want)
    changed = [k for k in want if not torch.equal(want[k], load_file_any(tmp_path / "base", k))]
    assert len(changed) == 2 * len(TARGETS)          # every LoRA target in both layers moved
    for k in want:
        assert got[k].dtype == torch.bfloat16 and torch.equal(got[k], want[k]), k
    index = json.loads((tmp_path / "out" / "model.safetensors.index.json").read_text())
    assert set(index["weight_map"]) == set(got)
    merged = transformers.AutoModelForCausalLM.from_pretrained(tmp_path / "out", torch_dtype=torch.bfloat16)
    assert torch.equal(merged.model.layers[1].mlp.down_proj.weight, want["model.layers.1.mlp.down_proj.weight"])


def test_unused_adapter_weights_stop_the_merge(tmp_path):
    torch.manual_seed(0)
    cfg = transformers.Qwen2Config(vocab_size=300, hidden_size=32, intermediate_size=64, num_hidden_layers=1,
                                   num_attention_heads=4, num_key_value_heads=2)
    base = transformers.Qwen2ForCausalLM(cfg).to(torch.bfloat16)
    base.save_pretrained(tmp_path / "base")
    lora = peft.get_peft_model(base, peft.LoraConfig(r=4, lora_alpha=8, target_modules=["q_proj"]))
    lora.save_pretrained(tmp_path / "adapter")
    other = transformers.Qwen2ForCausalLM(transformers.Qwen2Config(
        vocab_size=300, hidden_size=32, intermediate_size=64, num_hidden_layers=1, num_attention_heads=4,
        num_key_value_heads=2)).to(torch.bfloat16)
    sd = {k.replace("layers.0", "layers.7"): v for k, v in other.state_dict().items()}   # no layer 0
    from safetensors.torch import save_file
    save_file({k: v.contiguous() for k, v in sd.items() if "embed" not in k}, tmp_path / "base" / "model.safetensors",
              metadata={"format": "pt"})
    with pytest.raises(ValueError, match="not in the base model"):
        merge_lora.merge_by_shard(tmp_path / "base", tmp_path / "adapter", tmp_path / "out")


def load_file_any(folder, key):
    for f in folder.glob("model*.safetensors"):
        t = load_file(f)
        if key in t:
            return t[key]
    raise KeyError(key)
