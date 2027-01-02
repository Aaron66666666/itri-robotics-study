"""The words wishes.py and mentions.py both need: numbers, and the names of the things the arm can handle"""
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / 'projects/arm_vehicle/scripts'), str(REPO / 'ai-agent')]
from robot_agent.arm_tools import EN_OBJECTS, OBJECTS  # noqa: E402

# ---- numbers
UNIT = {'一': 1, '二': 2, '兩': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9}
ENGLISH = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10}
U = ''.join(UNIT)
WHOLE = rf'(?![\d十{U}])'                       # the number ends here: 「二」 in 「十二」 is no number of its own
NUMBER = rf'(?:(?<![\d十{U}])(?:\d{{1,3}}|[{U}]?十[{U}]?|[{U}]){WHOLE}|\b(?:{"|".join(ENGLISH)})\b)'


def number(word):
    """12 from 「12」 and 「十二」, 2 from 「兩」 and 'two'"""
    word = word.strip().lower()
    if word.isdigit():
        return int(word)
    if word in ENGLISH:
        return ENGLISH[word]
    tens, ten, ones = word.partition('十')
    return UNIT.get(tens, 1) * 10 + UNIT.get(ones, 0) if ten else UNIT[word]


# ---- things
NAMES = sorted(((n, t) for t, (_, _, zh) in OBJECTS.items() for n in (*zh, *EN_OBJECTS[t])), key=lambda p: -len(p[0]))
THING = '(?:' + '|'.join(rf'\b{n}s?\b' if n.isascii() else re.escape(n) for n, _ in NAMES) + ')'
CARRY = '送拿載帶搬運遞'
MEASURE = '個支只瓶杯罐件份趟次組'                # how things are counted; orders are counted with 張


def things_in(text):
    """['cup', 'bottle'] in the order in which they are named"""
    out = []
    for m in re.finditer(THING, text, re.I):
        thing = next(t for n, t in NAMES if re.fullmatch(n + ('s?' if n.isascii() else ''), m.group(0), re.I))
        if thing not in out:
            out.append(thing)
    return out


# ---- what a sentence wants, in one word
SOON = rf'(?:{NUMBER}|幾)\s*分鐘?\s*[之以]?內|半\s*個?\s*(?:小時|鐘頭)\s*[之以]?內|\bwithin\b.{{1,12}}\bminutes?\b'          # 「三分鐘內要到」
URGENT = SOON + r'|(?<!不)(?<!不太)(?<!別)(?<!不用)急(?!診|救)|(?:比較|很)趕|(?<!不)趕時間|馬上|立刻|立即|趕快|趕緊|盡快|儘快|(?<!不用)(?<!別)(?<!不要)快一?[點些]|(?:要|(?<!趕)(?<!盡)(?<!儘))快(?=[送拿載帶搬]|\s*$)|火速|優先|插隊|\b(?:urgent|immediately|asap|right away|hurry|quickly)\b'
STRUCK_OUT = r'(?<!不要)(?<!不用)(?<!不必)(?<!不能)(?<!別)(?:取消|刪|撤|作廢)|(?<!not )(?<!don.t )\b(?:cancel|delete|remove|drop)\b'          # only said about orders
TOLD_NOT = rf'(?:(?<!要)不要|不用|不必|(?<!需)不需要|(?<![分特各個])別)(?=了|啦|囉|喔|[{CARRY}做弄去到放留]|[那這](?!麼|樣)|第|的|\s*[#\d]|{THING}|\s*$)'          # not 「不要急」「不用謝」
