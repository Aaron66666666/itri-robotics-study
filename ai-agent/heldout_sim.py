"""How close a command is to the evaluation sentences, so training data can stay apart from them.

Used by tools/gen_train_data.py (skip such commands) and train/prepare_sft.py (leave them out of
training). From 2026-12-17 (user's choice) the cut is 0.8 and the dev set counts too: 4.2% of the
kept data was 0.8-0.9 alike to an evaluation sentence when the cut was 0.9.
"""
import difflib
import re
from functools import lru_cache

from heldout_cases import HELDOUT, HELDOUT2, HELDOUT3, HELDOUT4

MAX_SIM = 0.8

HELD = [c["task"] for c in HELDOUT + HELDOUT2 + HELDOUT3 + HELDOUT4]
try:   # the user's own set 5 (not in git, never read): only to keep its commands out of the data
    from heldout5_cases import HELDOUT5
    HELD_ALL = HELD + [c["task"] for c in HELDOUT5 if isinstance(c, dict) and isinstance(c.get("task"), str)]
except Exception:
    HELD_ALL = HELD


def norm(text):
    return re.sub(r"[\s，。？！、,.?!]", "", text.lower())


@lru_cache(maxsize=None)
def _evaluation_sentences():
    import eval_team   # the dev set; imported late (it pulls in the agent code)
    return tuple({norm(t) for t in HELD_ALL + [c["task"] for c in eval_team.CASES]})


@lru_cache(maxsize=100000)
def heldout_similarity(task):
    """Highest similarity (0-1) of a command to any evaluation sentence (sets 1-5 and dev)."""
    t = norm(task)
    return max(difflib.SequenceMatcher(None, t, h).ratio() for h in _evaluation_sentences())


def too_close(task):
    return heldout_similarity(task) >= MAX_SIM
