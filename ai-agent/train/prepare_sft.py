#!/usr/bin/env python3
"""Kept conversations (tools/gen_train_data.py) -> train / validation sets for fine-tuning.

  ~/train_venv/bin/python train/prepare_sft.py --data ~/agent_train_data ~/agent_train_data/round2 \
      --out ~/agent_train_data/sft --tokenizer ~/models/qwen2.5-3b-instruct
Both roles of one command go to the same split (5 % validation, by command id).
"""
import argparse
import hashlib
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from data_quality import DROP_FLAGS, cut_after_reason, look_first, mistake_turns, prune_refused, quality_flags  # noqa: E402
from robot_agent.arm_tools import area_of  # noqa: E402  (data_quality put the agent folder on the path)
from robot_agent.vehicle_tools import VEHICLE_SYSTEM_PROMPT  # noqa: E402
from sft_format import to_hf  # noqa: E402
sys.path.insert(0, str(Path(__file__).parents[1] / "tools"))
from gen_vehicle_data import usable  # noqa: E402
from heldout_sim import MAX_SIM, heldout_similarity, vehicle_similarity  # noqa: E402  (ai-agent folder, as above)


# Kinds with few command texts (10 swap texts), where the arrangement on the table is what varies:
# capped per text and starting areas, else the cap of 4 left 29 single-agent swaps (2026-12-07).
# The questions too: 44 "where", 19 "list" and 15 "count" team examples were left in round 7
# (2026-12-15).
SETUP_KEYED = {"swap", "both_same", "where", "list", "count", "list_where"}


def closeness(row, text):
    """How close a command is to an evaluation sentence; the vehicle has its own, place names not counted."""
    if row["mode"] != "vehicle":
        return heldout_similarity(text)
    case = row["case"]
    names = [n for p in case["places"] for n in (*p["zh"], *p["en"])]
    return vehicle_similarity(text, names + ([case["unknown"]] if "unknown" in case else []))


def todays_prompt(mode, messages):
    """The vehicle's conversations with the system prompt that is in use now: it grew after the first were made (2026-12-31)."""
    if mode != "vehicle" or messages[0]["role"] != "system":
        return messages
    return [{**messages[0], "content": VEHICLE_SYSTEM_PROMPT}, *messages[1:]]


def task_key(row, text):
    """Conversations with the same key are examples of one command (--max-per-task)."""
    case = row.get("case") or {}
    if row["mode"] == "vehicle":   # the scene and where the vehicle is are what vary
        return (row["mode"], text, case.get("at"), *sorted(p["id"] for p in case["places"]))
    key = (row["mode"], text)
    if row["category"] in SETUP_KEYED:
        key += tuple(sorted((o, area_of(*xy) or "none") for o, xy in (case.get("setup") or {}).items()))
    return key


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data", nargs="+", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--tokenizer")
    p.add_argument("--val", type=float, default=0.05)
    p.add_argument("--no-filter", action="store_true", help="keep conversations with quality flags (round 1)")
    p.add_argument("--mistakes", choices=["drop", "mask"], default="drop",
                   help="conversations with refused or needless steps: drop them (round 2) or keep them "
                        "with no loss on those steps (round 3); blind guesses are dropped either way")
    p.add_argument("--max-per-task", type=int, default=0,
                   help="at most N conversations per (mode, command text); 0 = no cap (rounds 1-2)")
    p.add_argument("--max-heldout-sim", type=float, default=MAX_SIM,
                   help="leave out commands this similar or more to an evaluation sentence (sets 1-5 and "
                        "dev); 0.8 from 2026-12-17 (user's choice), 1.1 keeps them all")
    a = p.parse_args()
    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    tok = None
    if a.tokenizer:
        from transformers import AutoTokenizer
        tok = AutoTokenizer.from_pretrained(Path(a.tokenizer).expanduser())
    files = {"train": open(out / "train.jsonl", "w"), "val": open(out / "val.jsonl", "w")}
    counts, lengths, dropped, per_task, capped, masked = {"train": 0, "val": 0}, [], {}, {}, 0, 0
    close = {}   # mode -> conversations left out for being close to an evaluation sentence
    rows = []   # (conversation, no-loss replies) that passed the quality filter
    for d in a.data:
        for line in open(Path(d).expanduser() / "kept.jsonl"):
            r = json.loads(line)
            text = next((m.get("content") for m in r["messages"] if m["role"] == "user"), "") or ""
            if closeness(r, text) >= a.max_heldout_sim:
                close[r["mode"]] = close.get(r["mode"], 0) + 1
                continue
            if r["mode"] == "single" and r["category"] == "swap":
                # none of rounds 4-5 had a clean one; a refused call changes nothing, so drop it
                # instead of masking the reply it was in (2026-12-07)
                r["messages"] = prune_refused(r["messages"])
            if r["mode"] == "single":
                # the team keeps its replies: the Predictor checks each move there, and it passed
                # every development command in round 6 (2026-12-12)
                r["messages"] = look_first(r["messages"])
            r["messages"] = todays_prompt(r["mode"], cut_after_reason(r["messages"], r["category"]))
            flags = quality_flags(r["messages"], r["category"], r["mode"],
                                  on_table=set((r.get("case") or {}).get("setup") or {}))
            if r["mode"] == "vehicle" and not flags & DROP_FLAGS and not usable(r):
                # graded when it was made, but the rules for what is true got stricter since
                dropped["vehicle/untrue"] = dropped.get("vehicle/untrue", 0) + 1
                continue
            no_loss = []
            if a.mistakes == "mask" and not a.no_filter and flags and not flags & DROP_FLAGS:
                turns = mistake_turns(r["messages"])
                asst = [i for i, m in enumerate(r["messages"]) if m["role"] == "assistant"]
                no_loss = [k for k, i in enumerate(asst) if i in turns]
                masked += 1
                flags = set()
            if flags and not a.no_filter:
                for f in flags:
                    key = f"{r['mode']}/{f}"
                    dropped[key] = dropped.get(key, 0) + 1
                continue
            task = task_key(r, text)
            calls = sum(len(m.get("tool_calls") or []) for m in r["messages"])
            per_task.setdefault(task, []).append(((bool(no_loss), calls, len(rows)), len(rows)))
            rows.append((r, no_loss))
    # The cap keeps the cleanest conversations of each command: no refused or needless step
    # first, then the fewest tool calls, then the order the data folders were given in.
    keep = set(range(len(rows)))
    if a.max_per_task:
        for cands in per_task.values():
            for _, i in sorted(cands)[a.max_per_task:]:
                keep.discard(i)
        capped = len(rows) - len(keep)
    for i, (r, no_loss) in enumerate(rows):
        if i in keep:
            msgs, tools = to_hf(r["messages"], r["tools"])
            split = "val" if int(hashlib.md5(r["id"].encode()).hexdigest(), 16) % 1000 < a.val * 1000 else "train"
            files[split].write(json.dumps({"id": r["id"], "mode": r["mode"], "category": r["category"],
                                           "messages": msgs, "tools": tools, "no_loss": no_loss},
                                          ensure_ascii=False) + "\n")
            counts[split] += 1
            if tok and len(lengths) < 400:
                text = tok.apply_chat_template(msgs, tools=tools, tokenize=False)
                lengths.append(len(tok(text, add_special_tokens=False)["input_ids"]))
    for f in files.values():
        f.close()
    summary = {"counts": counts, "close_to_evaluation": close, "dropped_by_flag": dropped, "capped": capped, "masked": masked,
               "masked_kept": sum(1 for i in keep if rows[i][1])}
    if lengths:
        summary["tokens_sample"] = {"n": len(lengths), "median": statistics.median(lengths), "max": max(lengths)}
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
