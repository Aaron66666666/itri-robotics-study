#!/usr/bin/env python3
"""Tell the vehicle where to go, in Chinese.

  python3 run_vehicle.py --backend fake "去貨架"                     no simulator: the vehicle only exists in memory
  ../projects/factory_scene/scripts/talk.sh                          the vehicle in Gazebo (sets up ROS 2 and the model)

Who decides what:
  the language model   understands the sentence and picks a tool (list_places, go_to, stop)
  vehicle_policy       code that refuses a drive the user did not ask for
  Nav2                 path, speed, collisions
  stop_now             code, not the model: a "stop" typed while driving brakes at once, and nothing more is driven
                       for this command
  FactCheck            code: a reply that is not true is replaced by what really happened
"""

import argparse
import json
import re
import signal
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from robot_agent.loop import run_agent  # noqa: E402
from robot_agent.tools import ToolRegistry  # noqa: E402
from robot_agent.vehicle_report import FactCheck, in_chinese  # noqa: E402
from robot_agent.vehicle_tools import (FakeVehicle, VEHICLE_SYSTEM_PROMPT, VehicleSession, build_vehicle_tools,  # noqa: E402
                                       vehicle_policy)

DEFAULT_MODEL = "raw:agent-sft-7b-r7+" + str(Path.home() / "models/qwen2.5-7b-instruct")
# While the vehicle drives, braking once too often is harmless and once too few is not: any of these words is enough.
BRAKE = r"停(?!車[場位格點區])|煞車|剎車|別動|不要動|別開|不要開|等一下|等等|小心|危險|\b(?:stop|halt|freeze|brake|wait)\b"
KEEP_GOING = r"(?:不要|不用|別|不必|不准)停(?!在)"
DONE = {"model_error": "語言模型沒有回應", "max_turns": "試了太多次還是沒有結果"}


def stop_now(text: str) -> bool:
    return bool(re.search(BRAKE, re.sub(KEEP_GOING, "", text), re.I))


class Talker:
    """One command at a time in its own thread, so that "stop" is read while the vehicle drives."""

    def __init__(self, vehicle, model, say=print, details=False):
        self.session = VehicleSession(vehicle)
        self.registry = ToolRegistry(build_vehicle_tools(self.session))
        self.model, self.say, self.details = model, say, details
        self.worker: threading.Thread | None = None

    @property
    def busy(self) -> bool:
        return self.worker is not None and self.worker.is_alive()

    def hear(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        if self.busy:
            if stop_now(text):
                self.session.backend.halt()
                self.say("[程式] 已煞車。")
            else:
                self.say("[程式] 還在做上一件事。要停車請輸入「停」，其他指令請等它做完。")
            return
        self.session.backend.resume()
        self.worker = threading.Thread(target=self._run, args=(text,), daemon=True)
        self.worker.start()

    def _run(self, task: str) -> None:
        try:
            check = FactCheck(task, self.session)

            def on_event(kind, data):
                check.hear(kind, data)
                self._show(kind, data)
            r = run_agent(self.model, self.registry, VEHICLE_SYSTEM_PROMPT, task, max_turns=8,
                          on_event=on_event, policy=vehicle_policy(task, self.session))
            text = DONE.get(r.stop_reason, r.stop_reason)
            if r.stop_reason == "final":
                text, wrong = check(r.final_text)
                if wrong:
                    self.say(f"[事實檢查] 模型說的和真實狀態不符，已換掉。模型原本說：{r.final_text or '（沒有回答）'}")
                    if self.details:
                        self.say("[事實檢查] " + "；".join(wrong))
            self.say("車子：" + text)
        except Exception as e:  # noqa: BLE001 - whatever goes wrong, the vehicle must not keep driving
            self.session.backend.stop()
            self.say(f"[程式] 發生錯誤，已停車：{e}")

    def _show(self, kind: str, data: dict) -> None:
        if kind == "tool_call":
            args = "、".join(str(v) for v in data["arguments"].values())
            self.say({"go_to": f"[模型] 要車子去：{args}", "list_places": "[模型] 查地點和車子的位置",
                      "stop": "[模型] 停車"}.get(data["name"], f"[模型] {data['name']}({args})"))
        elif kind == "policy_refused":
            self.say("[安全規則] 不准開：" + in_chinese(data["reason"]))
        elif kind == "tool_result" and self.details:
            self.say("[工具] " + data["content"])
        elif kind == "tool_result" and data["name"] == "go_to":
            d = json.loads(data["content"])
            if d.get("success"):
                left = d.get("distance_from_target_m")
                self.say(f"[導航] 到了{d['place']}" + (f"，離停車點 {left} 公尺" if left is not None else "（本來就在）"))
            elif "place" in d:
                self.say(f"[導航] 沒有到{d['place']}：{in_chinese(d.get('error', '停在太遠的地方'))}")

    def wait(self) -> None:
        if self.worker:
            self.worker.join()


def make_vehicle(kind: str):
    if kind == "fake":
        return FakeVehicle()
    from robot_agent.nav2_vehicle import Nav2Vehicle      # only here: needs ROS 2
    return Nav2Vehicle()


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", nargs="*", help="one or more sentences; without any, type them one by one")
    p.add_argument("--backend", choices=["nav2", "fake"], default="nav2")
    p.add_argument("--model", default=DEFAULT_MODEL, help="raw:NAME+TOKENIZER_DIR, hf:DIR, or the name of an Ollama model")
    p.add_argument("--details", action="store_true", help="show everything the tools answer")
    a = p.parse_args()
    from eval_vehicle import load_model
    if a.backend == "nav2":
        print("等導航準備好（最多一分鐘）…", flush=True)
    try:
        vehicle = make_vehicle(a.backend)
    except RuntimeError as e:
        print(f"不能開車：{e}", file=sys.stderr)
        return 2
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))    # closing the window = Ctrl+C
    signal.signal(signal.SIGHUP, signal.getsignal(signal.SIGTERM))
    talker = Talker(vehicle, load_model(a.model), say=lambda s: print(s, flush=True), details=a.details)
    names = talker.session.names()
    try:
        if a.command:
            for text in a.command:
                print("你：" + text, flush=True)
                talker.hear(text)
                talker.wait()
            return 0
        print(f"可以去的地方：{names}。直接打字指揮車子；開車途中打「停」會馬上煞車；離開請打 q。", flush=True)
        for line in sys.stdin:
            if line.strip().lower() in ("q", "quit", "exit", "離開"):
                break
            talker.hear(line)
    except KeyboardInterrupt:
        pass
    finally:
        if talker.busy:
            vehicle.stop()
            print("[程式] 已停車。", flush=True)
            talker.worker.join(5.0)      # until Nav2 has cancelled the drive
        if hasattr(vehicle, "close"):
            vehicle.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
