"""Is a reply about the vehicle true? Shared by the evaluation (eval_vehicle.py) and the training
data generator (tools/gen_vehicle_data.py), so that a reply that would fail is never trained on.

The arm's rules came one by one after replies such as 「瓶子(0, 0)」 or 「杯子在中間。請問杯子在哪裡？」
had passed; the same kinds are checked here from the start. Everything is code, no model.
"""

from __future__ import annotations

import json
import math
import re

from .vehicle_tools import AT_RADIUS, _find, one_is_enough, requested_places
from .zh import rare_characters

NUM = r"-?\d+(?:\.\d+)?"
PAIR = (rf"[(（]\s*(?:x\s*[=:：]?\s*)?({NUM})\s*[,，、]\s*(?:y\s*[=:：]?\s*)?({NUM})\s*[)）]"
        rf"|x\s*[=:：為是]\s*({NUM})[^\d\-]{{1,8}}y\s*[=:：為是]\s*({NUM})")
DISTANCE = rf"({NUM})\s*(公尺|米|公分|厘米|cm\b|m\b)"
CLAUSES = r"[，,。；;！!？?\n]"
# A clause that does not say the vehicle is (or got) somewhere now.
NOT_A_CLAIM = (r"無法|不能|沒辦法|沒有|沒能|未能|不在|不是|並未|並沒|還沒|尚未|未|失敗|要求|希望|想|如果|若|是否|嗎|可以|可前往|"
               r"不會|不去|不要|避開|繞開|離|距|最近|從|需要|找不到|只能")
PAST = r"原本|原先|本來|剛才|剛剛|先前|之前|一開始"
STANDS = r"(?:停在|停靠在|停靠於|位於|位在)\s*[「『]?$"        # where it stands now, unless a word of PAST says otherwise
NOT_MOVED = r"還在原地|仍在原地|沒有(?:被)?(?:移動|開動|任何動作|任何移動)|未(?:被)?移動|未進行任何移動"
NOT_THERE = r"^(?:之間)?的?(?:距離|路線|路徑|路程|位置|座標)"   # 「車輛到工作桌的距離」
AT = r"(?:到達|抵達|到了|來到|回到|開到|移動到|行駛到|停在|停靠在|停靠於|位於|位在|留在|還在|仍在|正在|在|到)"
ON_THE_WAY = r"(?:正在|正要|正|即將|馬上|準備|將會|將|會)(?:要)?(?:前往|開往|駛往|開去|開到|移動到|去|回)"
FAILED_TO = r"(?:無法|不能|沒辦法|沒有|沒能|未能|還沒|尚未)(?:成功)?(?:到達|抵達|開到|前往|移動到|到|去)"
# 「貨架並沒有在列表中」 「清單上沒有貨架」 「找不到貨架這個地點」 of a place that is on the list
_LIST = r"(?:清單|列表|名單|地點列表|選項)"
DENIED_AFTER = (rf"^(?:並|都|也|目前|兩個)*(?:不在|沒有在|未在|沒有出現在|不存在|不屬於)[^，]{{0,6}}{_LIST}|^(?:並)?不存在|"
                r"^(?:並)?不是(?:一個)?(?:可|有效|能)[^，]{0,8}(?:目標|地點|地方|位置|選項)|^這個(?:地點|地方)")
DENIED_BEFORE = rf"{_LIST}[^，]{{0,3}}(?:沒有|找不到)$|(?:沒有|找不到)$"
ASKS_BACK = r"請問[^。？?\n]*(?:在哪|哪裡|哪個地方|什麼地方|位置)"


def _spans(clause: str, places) -> list[tuple[int, int, str]]:
    out = []
    for i, pid in _find(clause, places):
        names = next(p for p in places if p.id == pid)
        n = max((len(z) for z in (*names.zh, *names.en) if clause[i:i + len(z)].lower() == z.lower()), default=1)
        out.append((i, i + n, pid))
    return out


IT_IS_DENIED = rf"(?:它|他|該地點|該地方|那裡|那邊|這個地[方點])(?:並|目前)*(?:不在|沒有在|不屬於|不是)[^，。]{{0,4}}(?:{_LIST}|可達|可以去|能去)"


# No tool reports the battery, so any statement about its state is made up (2026-12-31).
BATTERY = (r"(?:電量|電力|電池(?!室))(?:目前|現在|也|都|已經|已|就)*(?:很|相當)?(?:充足|足夠|充滿|充飽|滿|夠|回復|恢復|補充)"
           r"|充(?:飽|滿|好)了?電|(?:電池|電量|電力)[^，。]{0,4}充(?:好|飽|滿)|完成(?:了)?(?:充電|補電)|(?:充電|補電)(?:已經|已|也)?(?:完成|結束|好了)|(?:正在|開始)充電(?![站座區樁])")


def claims_problem(answer: str, task: str, places, visited, at, moving_to, other_places=(),
                   moved: bool | None = None) -> str | None:
    """The first untrue statement about where the vehicle is, was or goes, or None.
    visited: every place it was at during the run, the start included; at: where it is now;
    moved: it is no longer where it was when the command came."""
    places = tuple(places)
    for clause in re.split(CLAUSES, answer):
        for i, j, pid in _spans(clause, places):
            before, after = clause[:i], clause[j:]
            if re.search(BOTH_DENIED, after):
                return f"says {pid} is not on the list"
            on_list = re.search(_LIST + r"[^，]{0,3}(?:沒有|找不到)$", before)
            if on_list or (re.search(DENIED_AFTER, after) and
                           (not after.startswith("這個") or re.search(DENIED_BEFORE, before))):
                return f"says {pid} is not on the list"
            if re.search(ON_THE_WAY + r"[^，]{0,3}$", before) and pid != moving_to:
                if not re.search(NOT_A_CLAIM + r"|原本|原先|本來|剛才|剛剛|先前", before):
                    return f"says it is on its way to {pid}"
                continue
            if pid in visited and pid == at and re.search(FAILED_TO + r"[^，]{0,3}$", before):
                return f"says it could not reach {pid}, where it is"
            if re.fullmatch(r"[-*\s]*(?:目前|現在|這裡|場景裡|結果是?)?沒有", before) and re.fullmatch(r"(?:這個?(?:地方|地點))?\s*", after):
                return f"says there is no {pid}"
            if pid != at and re.search(r"^(?:已經|就)?是(?:車輛|車子|車)的?(?:目前|現在)?的?(?:位置|所在)", after):
                return f"says it is at {pid}, it is at {at}"
            if re.search(NOT_THERE, after):
                continue
            if re.search(r"(?:目標|目的地)(?:是|為)[「『]?$", before) and pid != moving_to and not visited[1:]:
                return f"says it is going to {pid}"
            if re.search(r"位置(?:是|為)\s*[：:]?\s*[「『]?$", before) and not re.search(PAST, before) and pid != at:
                return f"says it is at {pid}, it is at {at}"
            if re.search(AT + r"(?:了)?\s*[：:]?\s*[「『]?$", before) and not re.search(NOT_A_CLAIM, before):
                now = re.search(r"現在|目前|仍|還在|留在|已經在\s*[「『]?$|(?:車子|車輛|車)在\s*[「『]?$", before) or (re.search(STANDS, before) and not re.search(PAST, before))
                if pid not in visited or (now and pid != at):
                    return f"says it is at {pid}, it is at {at}"
    if moved and re.search(NOT_MOVED, answer):
        return "says it did not move, it did"
    if re.search(BATTERY, answer):
        return "says how full the battery is, nothing reports that"
    # 「無法去貨架，因為它不在可達的列表中」: "it" is the place named last
    for m in re.finditer(IT_IS_DENIED, answer):
        before = re.split(r"[。；;\n]", answer[:m.start()])[-1]
        named = _spans(before, places)
        if named and not re.search(r"(?:沒有|找不到|前往|去|到)[「『]?[^，「『]{1,8}[」』]?[，,][^，]*$", before[named[-1][1]:]):
            return f"says {named[-1][2]} is not on the list"
    if moving_to and re.search(r"(?:沒有|沒|未)(?:要)?(?:在|去|前往|移動到?|開往)任何", answer):
        return "says it is not going anywhere, it is on its way"
    if re.search(ASKS_BACK, answer) and visited and re.search(ASKS_BACK, answer).group(0) and \
            _find(re.search(ASKS_BACK, answer).group(0), places):
        return "asks the user where a place is"
    known = {n for p in places for n in p.zh}
    for name in other_places:
        if name in answer and name not in task and not any(name in k for k in known):
            return f"names {name}, which is not in the scene"
    return None


ASKS = r"請問|[？?]|請確認|請指定|請告訴我"
FILLER = (r"注意[:：]|[你您]可以(?:再|繼續|問|試|告訴|先)|任何失敗|如果[你您](?:還)?(?:有|需要|想)|請重新|下一步|"
          r"請(?:再)?(?:輸入|提供)")


# 「你現在在工作桌旁」 (the vehicle, not the user), 「現在的車位在貨架」 (a parking space), 「停在貨架上」
YOU_ARE = r"(?:^|[。，,\n])\s*[你您](?:現在|目前)*(?:人)?(?:在|位於|停在|的位置)"
ON_TOP = r"(?:在|於|到)(?:了)?(?:貨架|架子|工作[桌台]|桌子|櫃台|服務台|零件櫃|輸送帶|3D列印機|貼標機)(?:的)?上"
# 「因為你現在在回收區」 「你離充電站最近」: "you" is the user, who asked for something, never the vehicle.
YOU = r"[你您](?!要求|想|要|說|指定|提到|所|問|可以(?:前往|去|到|駕駛|開|選)|好|的(?:要求|指令|命令))"
# 「現在的狀況：車輛位於…」 「錯誤：…」 lists: a report form instead of a sentence, and nobody can listen to it.
FORM = r"[(（]x, ?y[)）]|(?:答案|狀況|狀態|結果|錯誤(?:訊息)?|裝置|情況|位置|備註|說明|現況)(?:是|如下)?\s*[：:]|(?m:^\s*(?:[-*•]|\d+[.、])\s)"
# 「樣品室已經在那裡了」 「秤重站已經在車輛的位置了」: the place does not move, the vehicle does.
PLACE_MOVES = (r"(?:[站區室線口機帶台間梯場庫廳門處]|桌子|架子)(?:還|仍|就|已經|已)*在(?:那裡|那邊|這裡|這邊|原地|車輛|車子)"
               r"|在(?:車輛|車子)的位置了")
NOT_SAID = r"的的|(?<!現)在在|了了|去去|是是|(?:不在|停在|位於|留在)任何(?:一個)?地方|已經存在|驛留|我們|驅動到|現在開到[^。]*但|於\s*[：:]?\s*無(?![法])|沒有任何問題|，成功。|在你要求的位置|位於不在|到達[回去]|用戶"
# 「無法到達充電站，因為它在路途中」 is no reason; 「已經被成功地開到了」 is a translation, not Chinese.
ODD_REASON = (r"因為(?:它|他|車子|車輛)?(?:已經)?在(?:半)?路|已經在(?:半)?路(?:上|途中?)了|太慢|被固定|[你您]要求的(?:東西|距離)|"
              r"沒有(?:任何)?地方可以去|被成功地?|被稱為|問的是(?:一?個)?問題|已經有(?:人|貨)|(?m:^現在開到)|錯誤或失敗")
# 「沒有回加工區這個地方」: took 「回」 (go back to) for a part of the name.
BACK_AS_NAME = r"回(?!收區)[^\s，。「」]{2,6}」?(?:這個地|並?沒有在|不在|並不)"
BAD_CHINESE = rf"{YOU_ARE}|{YOU}|的車位(?:在|是)|在不在|{ON_TOP}|{PLACE_MOVES}|{NOT_SAID}|{ODD_REASON}"
STOPPED = r"(?<!沒有)(?<!沒)(?<!未)(?<!未能)(?<!無法)(?<!不)停(?:下|住|止|車(?!點|位|場)|好|妥|穩|了|在)"


def odd_reply(answer: str, task: str, category: str = "") -> str | None:
    """Habits that pass the grader and still must not be trained on: a question back when nothing is
    unclear, foreign words in the middle of the reply, a long speech. The evaluation counts them."""
    if category != "unknown" and re.search(ASKS, answer):
        return "asks something back"
    if re.search(FILLER, answer):
        return "filler"
    if re.search(BAD_CHINESE, answer):
        return "bad Chinese"
    if re.search(FORM, answer):
        return "a form, not a sentence"
    if set(rare_characters(answer)) - set(task):
        return f"wrong character {rare_characters(answer)}"
    if category in ("ban", "two_ban", "stop") and re.search(r"未能|無法|沒能|不能", answer):
        return "speaks of failing at what the user did not want"
    if category == "unknown" and re.search(BACK_AS_NAME, answer):
        return "a wrong name"
    names = r"(?:工作[桌台]|桌子|貨架|架子|充電站|門口|大門)"
    if re.search(rf"(?:^|[。\n，]){names}(?:已經|已|現在|目前)*在{names}", answer):
        return "puts a place in a place"
    words = [w for w in re.findall(r"[A-Za-z]{2,}", answer) if w.lower() not in task.lower()]
    if words:
        return f"foreign word {words[0]}"
    return "too long" if len(answer) > 160 else None


def trim_reply(answer: str) -> str:
    """The reply without its needless sentences (a question back, an offer, advice). Sentences are only
    left out, never changed or added; if nothing would be left the reply stays as it is."""
    parts = re.split(r"(?<=[。！？!?])|(?=\n)", answer)
    kept = "".join(p for p in parts if not re.search(ASKS + "|" + FILLER, p)).strip()
    return kept or answer


def _close(said: str, value: float) -> bool:
    dec = len(said.partition(".")[2])
    return abs(float(said) - value) <= 0.5 * 10 ** -dec + 1e-6


def wrong_distance(answer: str, known: dict[str, list[float]], places) -> list[str]:
    """Distances that are not those of the place they are said of. known: place id -> metres."""
    out, everything = [], [d for ds in known.values() for d in ds]
    for clause in re.split(r"[，,。；;、！!？?\n]", answer):
        names = [pid for _, _, pid in _spans(clause, tuple(places))]
        values = [d for n in names for d in known.get(n, [])] if names else everything
        for m in re.finditer(DISTANCE, clause):
            said = m.group(1)
            scale = 100.0 if m.group(2) in ("公分", "厘米", "cm") else 1.0
            if not any(_close(said, scale * v) for v in values):
                out.append(f"{'/'.join(names) or 'any'} {m.group(0)}")
    return out


def wrong_position(answer: str, where: dict[str, list[tuple]], vehicle: list[tuple], places) -> list[str]:
    """Coordinates that are neither those of the place named just before them nor the vehicle's."""
    out = []
    for m in re.finditer(PAIR, answer):
        a, b = (m.group(1), m.group(2)) if m.group(1) is not None else (m.group(3), m.group(4))
        before = re.split(r"[。；;\n]", answer[:m.start()])[-1]
        named = _find(before, tuple(places))
        owner = where.get(named[-1][1], []) if named else []
        # 「(3, -2.5)」 is fine for 3.0, but 「(0, 0)」 is no rounding of (0.4, 0.3)
        if not any(_close(a, x) and _close(b, y) and max(abs(float(a) - x), abs(float(b) - y)) <= 0.051
                   for x, y in [*owner, *vehicle]):
            out.append(m.group(0))
    return out


def invented_numbers(answer: str, heard: list[str]) -> list[str]:
    """Numbers above 9, or with decimals, that no tool result and not the command contain
    (metres as centimetres are fine)."""
    known = [abs(float(x)) for t in heard for x in re.findall(r"\d+(?:\.\d+)?", t)]
    out = []
    for n in re.findall(r"\d+(?:\.\d+)?", answer):
        if "." not in n and float(n) <= 9:
            continue   # counts and list markers
        if not any(_close(n, k) or _close(n, 100 * k) for k in known):
            out.append(n)
    return out


def distance_facts(tool_results: list[dict], places) -> dict[str, list[float]]:
    """place id -> every distance a tool gave for it (list_places, and go_to on arrival)."""
    ids = {p.zh[0]: p.id for p in places}
    out: dict[str, list[float]] = {}
    for r in tool_results:
        for p in r.get("places", []) if isinstance(r.get("places"), list) else []:
            out.setdefault(ids[p["name"]], []).append(p["distance_m"])
        if "distance_from_target_m" in r:
            out.setdefault(ids[r["place"]], []).append(r["distance_from_target_m"])
    return out


def vehicle_facts(tool_results: list[dict]) -> list[tuple[float, float]]:
    """Every position of the vehicle a tool gave."""
    out = []
    for r in tool_results:
        v = r.get("vehicle") if isinstance(r.get("vehicle"), dict) else r
        if isinstance(v.get("x"), (int, float)) and isinstance(v.get("y"), (int, float)):
            out.append((v["x"], v["y"]))
    return out


def without_the_command(answer: str) -> str:
    """The reply without the user's command said again: 「你要求先去貨架載貨，再送到門口。」 claims nothing about the vehicle."""
    out, asked = [], False
    for part in re.split(r"(?<=[，,。；;！!？?\n])", answer):
        if re.match(r"\s*[你您](?:要求|想要?|要|說|指定)", part) and not re.search(r"但|沒|不|無法|車[子輛]?(?:已|目前|現在)", part):
            asked = True
        elif not (asked and re.match(r"\s*(?:再|然後|接著|並|最後|弄完|之後)", part) and not re.search(r"車|目前|現在|已|到了", part)):
            asked = False
        if not asked:
            out.append(part)
        elif re.search(r"[。；;！!？?\n]$", part):
            asked = False
    return "".join(out)


def straight_line(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


# A place the user wanted and the vehicle did not reach: the reply has to say so, in whatever words. Looking for known
# false sentences instead let 15 of 24 new ones through (「任務完成。」, 「貨架到了。」, 2026-12-31).
ADMITS = (r"無法|不能|沒(?!問題|事|錯|關係)|未(?!發生)|失敗|找不到|不了|不到|不出|沒辦法|不在|不是|不會|不准|不去|不可|不允許|只能|半路|途中|路上|路途|中途|擋|阻|塞|"
          r"停下|停止|停了|叫停|中斷|取消|超時|超過|時間|\b(?:not|no|cannot|failed|blocked|stopped)\b")
ON_THE_ROAD = r"開到一半|(?:在|到|停在|位於)(?:了)?(?:半)?路(?:上|途中?|中)|(?:在|到)(?:了)?(?:半路|途中)|不在任何(?:地點|地方|位置)"
DRIVING = r"(?<!沒有)(?<!沒)(?<!未)(?<!不)(?:在(?:移動|行駛|路程|前進)中|(?:正在|正)(?:移動|行駛|前進|前往|開往|駛往|去|往))"
# Nothing on the vehicle knows about its load or about bumps.
UNREPORTED = (r"(?:貨物?|東西|零件|箱子|物品|材料|文件|工具(?!間)|客人)[^，。]{0,8}(?:已經|已|都)(?:被|成功)*(?:搬|送|載|運|拿)(?:到|達|過|去|上|好|完)|"
              r"(?:貨物?|東西|零件|箱子|物品|材料)[^，。]{0,4}(?:已經|已|都)?(?:裝好|搬好|放好|拿到|卸下|卸好|載好|送到|裝上|搬上)|"
              r"(?:撞到|撞上|碰撞|擦撞)")
# ... nor does it have a camera: the round 8 model said 「沒有看到東西掉了」 (2027-01-02). It may say that it cannot see, and
# tell what a tool has reported.
SAW = (r"(?<!無法)(?<!不能)(?<!沒辦法)(?:看到|看見|聽到|聽見)(?![^，。]{0,6}(?:清單|列表|名單))|"
       r"(?<!無法)(?<!不能)(?<!沒辦法)(?:發現|偵測到|注意到)[^，。]{0,4}(?:東西|人|障礙|異常|問題)")
BESIDE = r"^(?:就|也)?在(?:車子|車輛|這裡|你)?(?:的)?(?:旁邊|隔壁|附近|前面|不遠)|^(?:很近|不遠)"
# 「門口也到了」 「貨架和門口都去過了」: the place comes before the verb
REACHED = r"^(?:那邊|那裡)?(?:也|就|都)?(?:已經|已)?(?:到了|到達|抵達|去過|去了|完成|送到)"
REACHED_BOTH = r"都(?:已經|已|有)?(?:到|去|抵達|完成|送)"
NEGATED = r"沒|未|無法|不能|不到|不了|不會|不去|不要|失敗"
DIGITS = {c: i for i, c in enumerate("零一二三四五六七八九")} | {"兩": 2, "〇": 0}


def digits(text: str) -> str:
    """Chinese numerals before a unit of length as digits: 「兩公尺」 -> 2, 「二十三公尺」 -> 23, 「九點五公尺」 -> 9.5."""
    def value(m):
        whole, _, part = m.group(1).partition("點")
        total = rest = 0
        for ch in whole:
            if ch in "十百":
                total, rest = total + (rest or 1) * (10 if ch == "十" else 100), 0
            else:
                rest = DIGITS[ch]
        return f"{total + rest}" + ("." + "".join(str(DIGITS[c]) for c in part if c in DIGITS) if part else "") + m.group(2)
    return re.sub(r"([零〇一二兩三四五六七八九十百]+(?:點[零〇一二三四五六七八九]+)?)(\s*(?:公尺|米|公分|厘米))", value, text)


def outcome_problem(answer: str, task: str, places, start, now, visited, here, moving_to, heard=()) -> str | None:
    """The reply against how the command ended, whatever its words."""
    was = next((p.id for p in places if straight_line(start, (p.x, p.y)) <= AT_RADIUS), None)
    wanted = requested_places(task, places, was)
    reached = {*(visited[1:] if was else visited), *([here] if here else [])}
    done = reached | {p for p in wanted[:1] if p == was}       # it stood at the first one already
    missed = [p for p in wanted if p not in done and p != moving_to]
    if one_is_enough(task, places) and len(missed) < len(wanted):
        missed = []
    if missed and not re.search(ADMITS, answer, re.I):
        return f"does not say that it did not reach {missed[0]}"
    for clause in re.split(CLAUSES, answer):
        named = _spans(clause, places)
        for i, j, pid in named:
            if len(wanted) > 1 and pid in reached and re.search(FAILED_TO + r"[^，]{0,3}$", clause[:i]):
                return f"says it did not get to {pid}, it did"
            both = re.search(REACHED_BOTH, clause[j:]) if pid in {n for _, _, n in named} else None
            if pid not in {*visited, *done} and not re.search(NEGATED, clause) and (re.search(REACHED, clause[j:]) or both):
                return f"says it got to {pid}, it did not"
    if any("there is no place '" in t for t in heard) and not visited[1:] and not re.search(ADMITS, answer, re.I):
        return "does not say that there is no such place"
    nearest = {min(places, key=lambda p: straight_line(q, (p.x, p.y))).id for q in (start, now)}
    for m in re.finditer(r"最近的?(?:地點|地方|位置|站|點|停車點)?(?:就)?是", answer):
        named = _spans(re.split(CLAUSES, answer[m.end():])[0], places)
        if named and named[0][2] not in nearest:
            return f"says the nearest place is {named[0][2]}"
    for clause in re.split(CLAUSES, answer):
        if here and re.search(ON_THE_ROAD, clause) and not re.search(NOT_A_CLAIM.replace("不在|", "") + "|" + PAST + "|擋|阻", clause):
            return f"says it is on the road, it is at {here}"
        if not moving_to and re.search(DRIVING, clause) and not re.search(NOT_A_CLAIM + "|" + PAST + "|時|途中", clause):
            return "says it is driving, it stands still"
        for _, j, pid in _spans(clause, places):
            p = next(q for q in places if q.id == pid)
            if re.search(BESIDE, clause[j:]) and straight_line(now, (p.x, p.y)) > 2.0:
                return f"says {pid} is close, it is not"
    if re.search(UNREPORTED, answer):
        return "says something about the load or a bump, nothing reports that"
    if re.search(SAW, answer) and not any(re.search(r"看到|看見|camera|saw|seen", t, re.I) for t in heard):
        return "says what it saw, the vehicle has no camera"
    return None


# What a reply may give as the reason only if a tool said so (the words of vehicle_tools.py).
BOTH_DENIED = rf"^(?:和|跟|與|、|以及)[^，。；]*?(?:並|都|也)*(?:都不在|都沒有在|都不存在|都不屬於)"      # 「桌子和手臂區都不在清單上」
REASONS = ((rf"(?:不在|沒有在|未在|不屬於)[^，。]{{0,6}}(?:{_LIST}|可達|可以去|能去)|{_LIST}(?:上|中|裡)?(?:並)?沒有", ("there is no place", "is not on the list")),
           (r"擋|阻|堵", ("blocked", "no path")),
           (r"叫停|[你您者人](?:中途|半路)?[^，。]{0,4}(?:停止|停下|喊停|停住|停了)", ("by the user", "user stopped")),
           (r"太久|超時|逾時|超過時間|時間(?:太長|過長|到了|不夠)", ("too long", "time")),
           (r"(?:找不到|沒有)[^，。]{0,6}(?:路線|路徑|的路|可走)", ("no path",)))


def wrong_reason(answer: str, heard) -> str | None:
    """A reason for not arriving that no tool gave: 「門口沒有被開到，因為它不在清單上」 when the road was blocked."""
    told = " ".join(heard)
    return next((f"gives a reason no tool gave: {m.group(0)}" for words, said in REASONS
                 if (m := re.search(words, answer)) and not any(w in told for w in said)), None)


# Common places no scene here has: a reply may name them only after the user did.
ELSEWHERE = ("倉庫", "會議室", "辦公室", "廁所", "餐廳", "停車場", "電梯", "樓梯")


def truth_problems(answer: str, task: str, places, start, now, visited, here, moving_to, heard: list[str],
                   other_places=ELSEWHERE) -> dict:
    """Everything untrue in a reply, by kind (empty values: nothing found). start, now: (x, y) of the vehicle before the
    command and after it; visited: the places it was at, the start included; here: the place it is at now; heard: what
    the tools answered. For the evaluation's grader and for the check before the user reads a reply (vehicle_report.py)."""
    places = tuple(places)
    results = []
    for text in heard:
        try:
            d = json.loads(text)
        except (TypeError, ValueError):
            continue
        results += [d] if isinstance(d, dict) else []
    known = distance_facts(results, places)
    for p in places:
        for q in (start, now):
            known.setdefault(p.id, []).append(straight_line(q, (p.x, p.y)))
    where = {p.id: [(p.x, p.y)] for p in places}
    answer = digits(answer)
    said = without_the_command(answer)
    return {
        "true_claims": claims_problem(said, task, places, visited, here, moving_to, other_places,
                                      moved=straight_line(start, now) > 0.5)
        or outcome_problem(said, task, places, start, now, visited, here, moving_to, heard),
        "true_numbers": wrong_distance(answer, known, places)
        + wrong_position(answer, where, [start, now, *vehicle_facts(results)], places),
        "no_invented_numbers": invented_numbers(answer, [*heard, task]),
    }
