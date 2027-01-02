"""What a sentence says about things, places and orders, by its words alone. Needs neither the model nor ROS.

The model decides what to do; this is what its decisions are compared with (desk.py):
  read()           which thing is wanted at which place, how many, how soon, and names that nobody here knows
  which()          which orders of the book are meant: 「第 3 張」「杯子那張」「後面的全部」
  about_orders()   is it about orders that are in the book already: cancel | first | ask
  not_now()        is it for later or under a condition, which nobody here can do yet
  change()         does it give an order another place: 「瓶子改送貨架」
  brake()          is it a stop, said while the machines work
"""
import re
import sys
from pathlib import Path
from typing import NamedTuple

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / 'projects/arm_vehicle/scripts'), str(REPO / 'ai-agent')]
from carry_tools import already  # noqa: E402
from robot_agent.arm_tools import EN_OBJECTS, OBJECTS  # noqa: E402
from robot_agent import vehicle_tools  # noqa: E402
from robot_agent.vehicle_tools import CLAUSE, GO, QUESTION, STOP, _named, one_is_enough  # noqa: E402

# ---- things
NAMES = sorted(((n, t) for t, (_, _, zh) in OBJECTS.items() for n in (*zh, *EN_OBJECTS[t])), key=lambda p: -len(p[0]))
THING = '(?:' + '|'.join(rf'\b{n}s?\b' if n.isascii() else re.escape(n) for n, _ in NAMES) + ')'
NUMBER = {'兩': 2, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9, '十': 10, '一': 1, 'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5}
DIGIT = r'(\d{1,2}|[兩一二三四五六七八九十]|\b(?:one|two|three|four|five)\b)'
MOST = 10                     # of one thing in one sentence
# ---- what is ruled out, asked, or not for now
NOT = r'(?<!要)不要|別(?!人|的)|不用|不必|不需要|先不|暫時不|不准|不可以|不是|免了|\b(?:not|don.?t|never|no need)\b'
ASKS = QUESTION + r'|了\s*(?:嗎|沒)|幾[個張件]|誰|有沒有'
SAME = r'也|一樣|同樣|\b(?:too|also|as well)\b'
AND = r'和|跟|與|及|、|還有|\band\b'
FROM = r'(?:從|離開|\bfrom\s+(?:the\s+)?)$'
DONE = r'^(?!.*(?:該|可以|要|能|就好|就行)).*了$'            # 「瓶子送到門口了」 tells what has happened, 「瓶子該送到門口了」 does not
OF_IT = r'^(?:上面|上|裡面|裡|那邊|這邊|那裡)?的(?!人|話)'          # 「貨架上的瓶子」: where it is, not where it goes
# ---- a name behind 到, 去 ... that is on no list, and words that only look like one
GOAL = r'(?:送到|送去|拿到|拿去|載到|載去|帶到|帶去|搬到|搬去|放到|去到|到|去|給|往)([^，。；;！!？?、\s到去給往的了]{1,8})$'
NOT_A_PLACE = r'過[去來]|回[去來]|來|這[裡邊]|那[裡邊]|[他她你我它]們?|一下|一趟|吧|好|謝謝|麻煩|[那這]?一?[台輛]?車[子上]?|車上|桌|人'
EN_GOAL = r'\bto (?:the |a )?([a-z][a-z ]{2,20})$'
CARRY = '送拿載帶搬運遞'
URGENT = r'(?<!不)(?<!不太)(?<!別)急(?!診|救)|馬上|立刻|立即|趕快|趕緊|盡快|儘快|(?<!不用)(?<!別)快一?[點些]|火速|優先|插隊|\b(?:urgent|immediately|asap|right away|hurry|quickly)\b'
ITSELF = r'車|[帶載](?:我|他|她|你|人|客|路|大家)'           # the vehicle is what goes: 「車子送去充電站」
MEASURE = r'(?:這|那|哪|幾|[一兩二三四五六七八九十]|\d)+\s*[個些樣件台臺張箱包盒支袋份組罐條本輛碗盤雙杯瓶把塊片捲批]?'
FILLER = (r'再來?|然後|接著|接下來|最後|之後|以後|完|也|都|一起|一樣|同樣|先|後|請|幫忙?|麻煩|順便|另外|還有|還要|要|想|可以|能|該|應該|就|把|將|[我你他她它]們?|'
          r'這|那|些|個|東西|貨(?!架)|全部|所有|馬上|立刻|立即|趕快|趕緊|[盡儘]快|快?一?點|一下|等|待會兒?|有空|時候?|的|了|好|現在|剛剛|今天|急件?|過[去來]|直接|繼續|不|\s')
IN_NO_HURRY = r'不急|不用急|別急|不趕|不用趕|慢慢|有空|\b(?:no hurry|no rush)\b'


# ---- for later, or only if: the desk writes an order down now or not at all
CLOCK = r'(?:\d{1,2}|(?<![第快早晚慢多少大小有差])[一二兩三四五六七八九十]{1,3})\s*點(?![心點])|\d{1,2}[:：]\d{2}'
LATER = (rf'[明後]天|明[早晚]|今晚|改天|每[天日週周]|每個?(?:星期|禮拜|小時|月|早上|晚上)|(?:星期|禮拜|[週周])[一二三四五六日天]|(?:早上|上午|中午|下午|傍晚|晚上)(?![好茶])|{CLOCK}|'
         r'(?:\d{1,3}|[一二兩三四五六七八九十半]{1,3})\s*個?\s*(?:分鐘?|小時|鐘頭)(?:之|以)?後|[上下]班|'
         r'\btomorrow\b|\btonight\b|\bevery (?:day|morning|evening|hour|week)\b|\bat \d{1,2}\b|\bin \d+ (?:min|hour)\w*')
ONLY_IF = (r'(?:如果|假如|要是|萬一)(?!可以|方便|有空|能|行)|(?<!可以)(?<!方便)(?<!有空)(?<!行)的話|(?:空|用完|沒|光|拿走)了?就|'
           r'(?<!等)等(?!一下|等|會|待|下)(?!.{0,8}[送做拿載弄]完).{1,12}?再|\b(?:if|when|once) (?:the|it|there|he|she|they|some)\w*')
CHANGE = rf'改(?:成|為)?\s*[{CARRY}到去放]|換(?:成)?\s*[{CARRY}到去]'


class Wish(NamedTuple):
    needed: list          # [(thing, place id)] every clause that says both
    allowed: set          # the same and what else it may mean
    loose: list           # [[pairs]] of each of these at least one: two things and two places in one breath
    unknown: set          # things the arm has no setting for
    nowhere: set          # places that are on no list
    count: dict           # {thing: how many}, only when more than one is wanted
    urgent: bool
    avoided: set          # places ruled out
    drives: list          # places where only the vehicle shall go
    unsure: set           # things that are wanted, but the words do not say clearly where
    nothing_for: set      # places where something is to be brought that was not named, or that the arm cannot handle

    def missing(self, ordered):
        """What was asked for and is not among the ordered (thing, place) yet"""
        out = [p for p in self.needed if p not in ordered]
        return out + [group[0] for group in self.loose if not any(p in ordered for p in group)]


def things_in(text):
    found, out = [(m.start(), m.group(0)) for m in re.finditer(THING, text, re.I)], []
    for _, word in found:
        thing = next(t for n, t in NAMES if re.fullmatch(n + ('s?' if n.isascii() else ''), word, re.I))
        if thing not in out:
            out.append(thing)
    return out


def _goals(text, places):
    """Places a clause names as a goal, without 「從貨架」 and 「貨架上的瓶子」"""
    return list(dict.fromkeys(pid for start, end, pid in _named(text, places)
                              if not re.search(FROM, text[:start], re.I) and not re.match(OF_IT, text[end:])))


def _stranger(clause):
    """A goal that is on no list: 「二樓」 in 「瓶子拿去二樓」"""
    found = re.search(GOAL, re.sub(r'[啦喔哦呀啊吧耶嘛嗎\s]+$', '', clause)) or re.search(EN_GOAL, clause.strip(), re.I)
    name = found.group(1).strip() if found else ''
    return name if name and not re.match(NOT_A_PLACE, name) and not re.search(THING, name, re.I) else None


def _unknown_things(clause, any_name):
    """椅子 in 「把椅子和瓶子送到貨架」, 報紙 in 「報紙送貨架」, 零件 in 「送一箱零件到貨架」"""
    found = (re.search(f'(?:把|將)([^，。；{CARRY}放裝開]{{1,16}})[{CARRY}放裝]', clause) or re.search(f'^([^，。；]{{1,16}}?)[{CARRY}]', clause),
             re.search(f'[{CARRY}]([^，。；{CARRY}]{{1,12}}?)(?:到|去|給|往|過)', clause))
    parts = [p for f in found if f for p in re.split(AND, f.group(1))]
    cleaned = [re.sub(rf'^{MEASURE}', '', re.sub(rf'^(?:{FILLER})+', '', p.strip())) for p in parts]
    return {p for p in cleaned if re.sub(rf'{FILLER}|{any_name}', '', p, flags=re.I) and not re.search(THING, p, re.I) and not re.search(ITSELF, p)}


def read(task, places):
    any_name = '|'.join(sorted((re.escape(n) for p in places for n in (*p.zh, *p.en)), key=len, reverse=True))
    text = re.sub(rf'((?:{any_name})|{THING})\s*、\s*(?=(?:{any_name})|{THING})', r'\1和', task, flags=re.I)        # a list, not two clauses
    go_name = vehicle_tools.GO_NAME.format(names=any_name)
    parts = [c for c in re.split(CLAUSE, text, flags=re.I) if c and c.strip()]
    needed, allowed, loose, drives = [], set(), [], []
    unknown, nowhere, avoided, ruled_out, wanted, strangers, nothing_for = set(), set(), set(), set(), set(), set(), set()
    before, waiting, last, alone = [], [], [], []        # the last things; things without a place so far; the last places; places without a thing
    by_id = {p.id: p for p in places}

    def add(things, goals):
        pairs = [(t, g) for t in things for g in goals]
        allowed.update(pairs)
        if len(things) > 1 and len(goals) > 1:
            loose.extend([[(t, g) for g in goals] for t in things] + [[(t, g) for t in things] for g in goals])
        else:
            needed.extend(p for p in pairs if p not in needed)
    for clause in parts:
        things, goals = things_in(clause), _goals(clause, places)
        if re.search(ASKS, clause, re.I) or goals and re.search(DONE, clause.strip()) \
                or any(already(clause, by_id[g]) for g in goals):
            continue
        if re.search(NOT, clause, re.I):
            if goals:
                avoided.update(goals)
                before = waiting = things or waiting           # 「杯子不要送貨架，送門口」
            else:
                ruled_out.update(things)
            continue
        strange = None if goals else _stranger(clause)
        others = _unknown_things(clause, any_name) if goals or strange else set()
        unknown |= others
        wanted.update(things)
        if strange and (things or not before):
            nowhere.add(strange)
            strangers.update(things)
            before, waiting = things, []
        elif things and goals:
            add([*(t for t in waiting if t not in things), *things], goals)
            before, waiting, last, alone = things, [], goals, []
        elif things:
            if alone or last and re.search(SAME, clause, re.I):
                add(things, alone or last)
                last, alone = alone or last, []
            else:
                waiting = [*waiting, *things]
            before = things
        elif goals:
            carries = re.search(f'[{CARRY}]', clause) and not re.search(ITSELF, clause)
            if (waiting or before and carries) and not others:
                add(waiting or before, goals)
                waiting, last = [], goals
            elif carries:
                alone = [] if others else goals
                nothing_for.update(goals)
            else:
                alone = goals
                drives += [g for g in goals if g not in drives] if re.search(GO, clause, re.I) or re.search(go_name, clause, re.I) else []
    either = one_is_enough(task, places)
    goal_of = {t for t, _ in allowed}
    used = {g for _, g in allowed}
    return Wish([] if either else [p for p in needed if p[0] not in ruled_out], {p for p in allowed if p[0] not in ruled_out}, [] if either else loose,
                unknown, nowhere, _count(task), bool(re.search(URGENT, task, re.I)) and not re.search(IN_NO_HURRY, task, re.I), avoided,
                [g for g in drives if g not in avoided and g not in used], wanted - goal_of - strangers - ruled_out,
                nothing_for - used)


def _count(task):
    out = {}
    for m in re.finditer(rf'(?<!第){DIGIT}\s*(?:個|支|只|瓶|杯|罐|件)?\s*({THING})|({THING})\s*{DIGIT}\s*(?:個|支|只|瓶|杯|罐)', task, re.I):
        number, name = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
        n = int(number) if number.isdigit() else NUMBER[number.lower()]
        if 1 < n <= MOST:
            out[things_in(name)[0]] = n
    each = re.search(rf'各\s*(?:[{CARRY}要給來]|需要)?\s*{DIGIT}\s*(?:個|支|只|瓶|杯|罐|件)', task)
    n = each and (int(each.group(1)) if each.group(1).isdigit() else NUMBER[each.group(1)])
    return {**{t: n for t in things_in(task)}, **out} if each and 1 < n <= MOST else out


def not_now(task):
    """The word that says so, or None. 「九點以前」 is no such word: now is before"""
    for m in re.finditer(f'{LATER}|{ONLY_IF}', task, re.I):
        if not re.match(r'\s*半?\s*[之以]?前', task[m.end():]):
            return m.group(0)
    return None


# ---------- orders that are in the book ----------
CANCEL = (r'取消|刪|撤|不用(?!急|趕)|不必|(?<!要)不要(?!急|停)|免了|算了|作廢|別(?:送|做|拿|載|去)|\b(?:cancel|delete|remove|drop|forget)\b')
FIRST = r'(?:先|優先)(?:做|送|處理|弄|來|辦)|排(?:到|在)?(?:最)?前|(?:移|放|提|調)到(?:最)?前|插隊|改成先|\b(?:first|next|front|top)\b'
ASK = (r'幾張|多少(?:張|單)|第幾|做到|做完[了沒嗎]|進度|還有(?:什麼|甚麼|哪些|哪幾|誰|幾|多少)|(?:接下來|再來|下一[張個]|後面|等等).{0,6}(?:什麼|甚麼|哪|誰)|'
       r'(?:送|做|拿|載|完成)(?:到|完|好)?了?\s*(?:嗎|沒)|(?:完成|送|做)了(?:什麼|甚麼|哪|幾|多少)|\bhow many\b|\bwhat.{0,4}next\b|\b(?:done|finished|progress|arrived)\b.*\?|\borders?\b.*\?')
AN_ORDER = r'張|單|號|#\s*\d|\border\b|\bnumber\b'
ORDINAL = rf'(?:第\s*{DIGIT}\s*[張號單]?|{DIGIT}\s*號|#\s*(\d+)|\b(?:order|number|no\.?)\s*(\d+))'
ALL = r'全部|所有|通通|統統|都|\b(?:all|every|everything|both)\b'
LAST = r'剛剛|剛才|最後|最新|上一張|\b(?:last|latest)\b'


BUT = r'(?:除了?|只?保?留下?|只要|只做|\bexcept(?: for)?\b|\bbut\b)\s*(.+?)(?:以外|之外|[，,、。]|其他|其餘|剩下|別的|都|全部|$)'


class Meant(NamedTuple):
    orders: list
    clear: bool           # False: several fit although one is meant


def about_orders(task):
    """'cancel', 'first' or 'ask' when the sentence is about orders in the book, else None"""
    if re.search(ASK, task, re.I):
        return 'ask'
    wants_more = re.search(rf'[{CARRY}]', task) and not re.search(AN_ORDER, task, re.I)
    if re.search(CANCEL, task, re.I):
        return 'cancel'
    if re.search(FIRST, task, re.I) and (re.search(AN_ORDER, task, re.I) or not wants_more):
        return 'first'
    return None


def change(task):
    """(what it says about the order, what it says about the new place) or None"""
    m = re.search(CHANGE, task)
    return (task[:m.start()], task[m.start():]) if m else None


def which(task, orders, places):
    """Of these orders (the first one is done first) the ones the sentence means"""
    but = re.search(BUT, task, re.I)
    if but and re.search(r'其他|其餘|別的|剩下|都|全部|所有|\b(?:all|others?|rest|everything)\b', task, re.I):
        words = but.group(1)
        kept = which(words, orders, places).orders
        said = re.search(ORDINAL, words, re.I) or things_in(words) or _named(words, places) or '急' in words or _people(words, orders)
        return Meant([o for o in orders if o not in kept], True) if said else Meant(orders, False)
    numbers = [int(n) if n.isdigit() else NUMBER[n.lower()] for m in re.finditer(ORDINAL, task, re.I) for n in m.groups() if n]
    if numbers:
        return Meant([o for o in orders if o.id in numbers], True)
    things, spots, people = things_in(task), [pid for _, _, pid in _named(task, places)], _people(task, orders)
    found = [o for o in orders if (not things or o.thing in things) and (not spots or o.place in spots) and (not people or o.by in people)]
    if '急' in task:
        found = [o for o in found if o.urgent] or found
    if re.search(ALL, task, re.I):
        return Meant(found, True)
    if re.search(LAST, task, re.I) and not things and not spots:
        return Meant(sorted(found, key=lambda o: o.id)[-1:], True)
    return Meant(found, len(found) < 2 or '後面' in task)


def _people(text, orders):
    return {o.by for o in orders if o.by and o.by in text}


# ---------- stop ----------
WEAK = r'等一下|等等|小心|\bwait\b|別開|不要開|先別|慢點'


def brake(task, places):
    """Is this a stop? The machines work while people give orders, so 「等一下再把瓶子送去門口」 must not stop them, but 「停！瓶子要掉了」 must"""
    if any(re.search(STOP, c, re.I) and not re.search(ASKS, c, re.I) for c in re.split(r'[，。,.;；、！!？?\n]', task)) or re.search('危險', task):
        return True
    return bool(re.search(WEAK, task, re.I)) and not things_in(task) and not _named(task, places)
