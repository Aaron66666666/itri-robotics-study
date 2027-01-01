"""Before the user reads a reply about the vehicle, code compares it with what really happened.

A false reply is replaced by what the vehicle and the tools know: which drive failed and why, and where the vehicle is
now. A true reply is not touched. Until 2026-12-31 the model's words went straight to the user; the round 7 model said
「車現在還在實驗室」 of a vehicle that stood half-way, and 「電量充足」 although nothing reports the battery.

The rules are those of the evaluation (vehicle_checks.truth_problems), so a kind of mistake they do not know still gets
through. Replies written here are for the user only: they never go into training data.
"""

from __future__ import annotations

import json
import re

from .vehicle_checks import ELSEWHERE, truth_problems
from .vehicle_tools import (BLOCKED_ON_THE_WAY, NO_PATH, QUESTION, STOPPED_ON_THE_WAY, TOOK_TOO_LONG, VehicleSession, _find,
                            avoided_places, requested_places, stop_only)

# The model reads the tools' and the policy's English; the user gets the same reason in Chinese.
REASONS = {"there is no place": "清單上沒有這個地方", "must not go to": "使用者說不要去那裡", "only said to stop": "使用者只說要停車",
           "only asked a question": "使用者沒有要求開車", "did not ask to go": "使用者沒有說要去那裡",
           "the user stopped the vehicle": "使用者已經喊停", "did not get to": "前一站沒有到，不繼續開",
           "is not on the list, so do not": "前一站不在清單上，不繼續開", "drive to": "順序不對，要先去前一站", NO_PATH: "找不到路線",
           STOPPED_ON_THE_WAY: "半路被叫停", BLOCKED_ON_THE_WAY: "半路停下，路被擋住", TOOK_TOO_LONG: "開太久，已停車",
           "did not answer": "導航沒有回應", "refused the goal": "導航不接受這個目的地"}
FAR = r"多遠|幾公尺|多少公尺|距離|多少米|幾米|\bhow far\b"
WHICH = r"哪些|哪幾|有哪|\b(?:which|what) places\b"
NEAREST = r"最近|\bnearest\b|\bclosest\b"


def in_chinese(reason: str) -> str:
    return next((zh for en, zh in REASONS.items() if en in reason), reason)


class FactCheck:
    """One command: make it before the model starts, give it the loop's events, call it with the reply."""

    def __init__(self, task: str, session: VehicleSession, other_places=ELSEWHERE):
        self.task, self.session, self.other_places = task, session, other_places
        self.start, self.was = session.backend.pose()[:2], session.at()
        self.facts: list[str] = []      # what the tools answered
        self.refused: list[str] = []

    def hear(self, kind: str, data: dict) -> None:
        if kind == "tool_result":
            self.facts.append(data["content"])
        elif kind == "policy_refused":
            self.refused.append(data["reason"])

    def __call__(self, answer: str | None) -> tuple[str, list[str]]:
        """(what the user should read, why the model's reply was replaced; empty when it was not)."""
        wrong = self.untrue(answer or "")
        if not wrong:
            return answer, []
        return self.what_happened() + ("車子沒有相機，看不到現場的情況。" if "no camera" in " ".join(wrong) else ""), wrong

    def _drives(self) -> dict[str, dict]:
        """place id -> the last answer of go_to about it."""
        out = {}
        for text in self.facts:
            try:
                d = json.loads(text)
            except ValueError:
                continue
            if isinstance(d, dict) and "place" in d and "success" in d:
                out[self.session.resolve(d["place"])] = d
        return out

    def untrue(self, answer: str) -> list[str]:
        if not answer.strip():
            return ["says nothing"]
        s = self.session
        visited = [i for i in (self.was, *(p for p, d in self._drives().items() if d["success"])) if i]
        found = truth_problems(answer, self.task, s.places.values(), self.start, s.backend.pose()[:2], visited, s.at(),
                               s.backend.moving_to, self.facts, self.other_places)
        return [f"{k}: {v if isinstance(v, str) else ', '.join(v)}" for k, v in found.items() if v]

    def what_happened(self) -> str:
        """Only facts of the vehicle and the tools, in fixed words."""
        s, task = self.session, self.task
        places, here, moving = tuple(s.places.values()), s.at(), s.backend.moving_to
        drives, wanted = self._drives(), requested_places(task, places, self.was)
        out = []
        for pid in dict.fromkeys([*drives, *wanted]):
            d = drives.get(pid)
            if pid == here or pid == moving:
                continue
            if d and d["success"]:
                out.append(f"到過{s.name(pid)}。")
                continue
            if pid == self.was == wanted[0] and not d:      # it stood at the first of several places already
                continue
            out.append(f"沒有到{s.name(pid)}：{in_chinese(d.get('error', '停在太遠的地方'))}。" if d else f"沒有去{s.name(pid)}。")
        if not wanted:
            out += [f"沒有去{s.name(pid)}。" for pid in s.places if pid in avoided_places(task, places) and pid not in (here, moving)]
        for name in dict.fromkeys(re.findall(r"there is no place '([^']*)'", " ".join([*self.facts, *self.refused]))):
            out.append(f"清單上沒有{'「' + name + '」' if name and name in task else '這個地方'}，可以去的地方有：{s.names()}。")
        if stop_only(task, places) and not moving:
            out.append("車子已停下。")
        already = here and drives.get(here, {}).get("note")
        named = [] if wanted else list(dict.fromkeys(pid for _, pid in _find(task, places) if pid != here))
        question = re.search(QUESTION, task, re.I)
        at = (f"車子本來就在{s.name(here)}，沒有移動" if already else f"車子現在在{s.name(here)}" if here
              else "車子現在在路上，不在任何地點")
        if question and named and not re.search(FAR, task, re.I) and here:
            at += "，不在" + "、".join(s.name(p) for p in named)
        out.append(at + (f"，正在前往{s.name(moving)}" if moving else "") + "。")
        if question or re.search(NEAREST, task, re.I):
            listed = s.list_places()
            self.facts.append(json.dumps(listed, ensure_ascii=False))
            metres = {s.resolve(p["name"]): p["distance_m"] for p in listed["places"]}
            if re.search(FAR, task, re.I):
                out += [f"離{s.name(p)} {metres[p]} 公尺。" for p in named]
            if re.search(NEAREST, task, re.I):
                p = min(metres, key=metres.get)
                out.append(f"最近的是{s.name(p)}，離這裡 {metres[p]} 公尺。")
            if re.search(WHICH, task, re.I):
                out.append(f"可以去的地方有：{s.names()}。")
        return "".join(out)
