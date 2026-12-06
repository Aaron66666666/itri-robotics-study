"""train_sft.span_loss: the same loss and gradients as the standard causal-LM loss (2026-12-06).
Needs torch and transformers (~/train_venv); skipped elsewhere."""
import sys
from pathlib import Path

import pytest

torch = pytest.importorskip("torch")
transformers = pytest.importorskip("transformers")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))
from train_sft import span_loss  # noqa: E402


def tiny_model():
    torch.manual_seed(0)
    cfg = transformers.Qwen2Config(vocab_size=300, hidden_size=32, intermediate_size=64, num_hidden_layers=2,
                                   num_attention_heads=4, num_key_value_heads=2, tie_word_embeddings=True)
    return transformers.Qwen2ForCausalLM(cfg)


def batch():
    ids = torch.randint(0, 300, (1, 40))
    labels = torch.full_like(ids, -100)
    labels[0, 12:20], labels[0, 30:37] = ids[0, 12:20], ids[0, 30:37]   # two assistant replies
    return {"input_ids": ids, "labels": labels, "attention_mask": torch.ones_like(ids)}


def test_span_loss_equals_the_standard_loss_and_gradients():
    model, inputs = tiny_model(), batch()
    n = torch.tensor(23)                       # trained tokens in the whole accumulated batch
    ref = model(**inputs, num_items_in_batch=n).loss
    ref.backward()
    g_ref = [p.grad.clone() for p in model.parameters()]
    model.zero_grad()
    ours = span_loss(model, inputs, n)
    ours.backward()
    assert torch.allclose(ours, ref, atol=1e-6)
    for a, b in zip(g_ref, (p.grad for p in model.parameters())):
        assert torch.allclose(a, b, atol=1e-6)
    # without a count it is the mean over this conversation's trained tokens
    assert torch.allclose(span_loss(model, inputs), model(**inputs).loss, atol=1e-6)


def test_trainer_trains_and_evaluates_with_span_loss(tmp_path):
    # the epoch-end evaluation goes through compute_loss(return_outputs=True); check it before a
    # 14-hour run reaches it
    from datasets import Dataset
    from train_sft import FreeCachedMemory, SpanLossTrainer, collate
    rows = [{k: v[0].tolist() for k, v in batch().items() if k != "attention_mask"} for _ in range(4)]
    args = transformers.TrainingArguments(output_dir=str(tmp_path), num_train_epochs=1, per_device_train_batch_size=1,
                                          per_device_eval_batch_size=1, gradient_accumulation_steps=2,
                                          eval_strategy="epoch", report_to=[], remove_unused_columns=False,
                                          prediction_loss_only=True, use_cpu=True, save_strategy="no")
    trainer = SpanLossTrainer(model=tiny_model(), args=args, train_dataset=Dataset.from_list(rows),
                              eval_dataset=Dataset.from_list(rows[:2]), data_collator=collate(0),
                              callbacks=[FreeCachedMemory()])
    trainer.train()
    hist = trainer.state.log_history
    assert any("eval_loss" in h and h["eval_loss"] > 0 for h in hist), hist
    assert trainer.state.global_step == 2
