"""Which orders of the book a sentence speaks about, by its words alone. Needs neither the model nor ROS.

  meant()    「第 3 張取消，第 5 張先做」: cancel 3, first 5. When it is not clear which one, the person has to say it: cancelling the
             wrong one is worse than asking
  asks()     is it a question about orders
  change()   another place or another thing for an order: 「瓶子改送貨架」, 「說錯了，是貨架不是門口」
  again()    the orders that are to be done once more: 「第 2 張再做一次」
"""
import re
from typing import NamedTuple

from words import CARRY, MEASURE, NUMBER, STRUCK_OUT, THING, TOLD_NOT, URGENT, names_of, number, things_in, turned_round
from robot_agent.vehicle_tools import _named

# ---- what is to be done with them
CANCEL = rf'{STRUCK_OUT}|{TOLD_NOT}|免了|算了|不算(?=數|\s*$)|拿掉|不[做送](?=了|\s*$)|\bforget\b'
FIRST = (r'(?:先|優先)(?:做|送|處理|弄|來|辦)|先\s*把.{1,14}?(?:做|送|處理|弄|辦)|排(?:到|在)?(?:最)?前|(?:排|插|移|放|調|提)(?:到|在)?.{1,14}?(?:前面|之前)|比(?!較).{1,14}?(?:更?早|優?先)|'
         r'(?:移|放|提|調|拉|搬)到(?:最)?前|往前(?:面)?(?:排|移|挪|調|放|拉)|提前|插隊|改成先|\b(?:first|next|front|top)\b')
AHEAD_OF = (r'(?:排|插|移|放|調|提)(?:到|在)?(?P<before>(?:(?!排|插|移|放|調|提|最前).){1,14}?)(?:的?前面|之前)|'           # 「排到第 2 張前面」
            r'比(?!較)(?P<than>.{1,14}?)(?:的?前面|之前|更?早|優?先)')                                               # 「比第 2 張先做」
AN_ORDER = r'[張號筆]|[那這]些|(?<![菜床傳名帳])單|#\s*\d|\border|\bnumber\b'
SAME = r'也|一樣|同樣|\b(?:too|also)\b'
POLITE = r'(?:可不可以|能不能|可否|可以|能)(.*?(?:先|插隊|取消|刪).*?)(?:嗎|呢|吧)?\s*[?？]?\s*$'          # 「第 3 張可以先做嗎」 is a wish
# ---- questions
FAILED = r'失敗|(?<![還尚])沒有?(?:做成|做好|做完|送到|送成|成功|完成)|\bfail'
NTH = rf'第\s*{NUMBER}\s*[張號]?'
ASK = (rf'幾張|幾點(?!心)|何時|多少(?:張|單)|第幾|做到(?!一半)|進行到|做完[了沒嗎]|進度|還有(?:什麼|甚麼|哪些|哪幾|誰|幾|多少)|(?:接下來|再來|下一[張個]|後面|等等).{{0,6}}(?:什麼|甚麼|哪|誰)|'
       rf'了\s*(?:嗎|沒)|誰(?:把|取消|刪)|{NTH}.{{0,8}}?(?:誰|什麼|甚麼|內容|狀況|情況|怎麼)|看一?[下看]?\s*{NTH}|還沒有?[到送來好]|多久|什麼時候|是不是|[{CARRY}做成](?:到|完|好|過)?了?\s*(?:嗎|沒(?!有?[{CARRY}做成]))|(?:{FAILED}).{{0,3}}(?:是|有)?哪|(?:完成|[{CARRY}做])了(?:什麼|甚麼|哪|幾|多少)|哪[些幾一]?[張單]|{NTH}(?:\s*呢|.*還是|.{{0,2}}(?:怎麼?樣|如何|[在到]哪|好了))|'
       r'\bhow many\b|\bwhat.{0,4}next\b|\b(?:done|finished|progress|arrived)\b.*\?|\borders?\b.*\?')
WHY = rf'(?:為什麼|為何|怎麼(?:會|沒|不|停)|原因|\bwhy\b).*(?:[張單{CARRY}做停]|失敗|不會?動|沒[有在]?動|\border|\bstop)|(?:[張單{CARRY}做停]|失敗|不動).*(?:為什麼|為何|原因)'
# ---- which ones
ITEM = (rf'(?:第|#|單號|訂單|\b(?:orders?|number|no\.?)\s)?\s*{NUMBER}(?!\s*(?:[{MEASURE}樓點分秒]|{THING}))\s*[張號單筆]?')
BETWEEN = r'\s*(?:、|,|和|跟|與|及|還有|\band\b|&)\s*'
UP_TO = r'\s*(?:到|至|~|～|-|–|—|\bto\b)\s*'
SEQUENCE = rf'{ITEM}(?:(?:{BETWEEN}|{UP_TO}){ITEM})*'
ALONE = r'(?:取消|刪[除掉]?|\b(?:cancel|delete))\s*(\d{1,3})\s*$|^把?\s*(\d{1,3})\s*(?:取消|刪|不要|不用|先做)'             # 「取消 4」
FROM_HERE = r'\s*的?\s*(?:以後|之後|後面|以下|開始|往後)'
UP_TO_HERE = r'\s*的?\s*(?:以前|之前|前面|以上)'
SEVERAL = rf'(?<!第)(?<!第\s)(?<!每){NUMBER}\s*[張筆單]'                                                     # 「兩張」: how many, not which
ALL = r'全部|所有|通通|統統|每一?[張單]|都|\b(?:all|every|everything|both)\b'
ALL_OF_THEM = r'全部|所有|通通|統統|每一?[張單]|\b(?:all|every|everything)\b'
BEHIND = rf'後面的?(?!\s*(?:[那這一]|{NUMBER}))'
MINE = r'我(?:剛剛?|剛才|今天|之前)?[下點叫訂]?的'              # 「我的單」, 「我剛下的那張」
JUST_NOW = r'剛剛|剛才|剛[下點叫訂]|上一?張'             # the last one of this person
LAST = rf'{JUST_NOW}|最後|最新|倒數(?!\s*第)|\b(?:last|latest)\b'
FROM_THE_END = rf'倒數\s*第\s*({NUMBER})\s*[張號]?'
NEXT = r'下一?張|接下來(?:那|的)?一?張|最前面的?(?:那)?一?張'
RUNNING = r'正在(?:做|送|跑|處理)的|(?:現在|目前)(?:正?在)?(?:做|送|跑|處理)的|目前這一?張'          # the one that is being done
THOSE = r'[那這]些'
OTHERS = r'其他|其它|其餘|剩下|別的|\b(?:others?|rest)\b'
SPARED = (r'(?:除了?|只?保?留下?(?!著)|只要|只做|\bexcept(?: for)?\b|\bbut\b)\s*(.+?)(?:以外|之外|[，,。]|其他|其餘|剩下|別的|都|全部|$)', r'^(.+?)(?:以外|之外)', rf'^(.*?)(?:{OTHERS})')


class Meant(NamedTuple):
    orders: list
    clear: bool           # False: the person has to say which one
    why: str = ''         # why it cannot be done as said
    words: str = ''       # what was said about them


def clauses(task):
    task = re.sub(r'(?<=\d)\s*[,，]\s*(?=\d)', '、', task)                  # 「第 2,4 張」
    return [c.strip() for c in re.split(r'[，,。；;！!？?\n]|\band\b(?!\s*(?:#|\d|order))', task, flags=re.I) if c.strip()]


def sequences(text):
    """Where orders are named by their numbers, like 「第 2 到第 4 張」. Not 「兩張」, which says how many, and not 「倒數第二張」"""
    return [m for m in re.finditer(SEQUENCE, text, re.I) if not re.search(r'倒數\s*$', text[:m.start()]) and (
        re.match(r'\s*(?:第|#|單號|訂單|order|number|no)', m.group(0), re.I) or '號' in m.group(0) or len(re.findall(NUMBER, m.group(0), re.I)) > 1)]          # 「2 到 4」 is a list


def numbers(text):
    """([2, 3, 4], where the words end) from 「第 2 到第 4 張」"""
    out, end = [], 0
    for m in sequences(text):
        said, last, span, end = m.group(0), None, False, m.end()
        for token in re.finditer(rf'(?P<n>{NUMBER})|(?P<to>{UP_TO})', said, re.I):
            if token['to']:
                span = last is not None
                continue
            n = number(token['n'])
            out = out[:-1] + list(range(min(last, n), max(last, n) + 1)) if span else out + [n]
            last, span = n, False
    if not out and (m := re.search(ALONE, text, re.I)):
        out, end = [int(m.group(1) or m.group(2))], m.end()
    return list(dict.fromkeys(out)), end


def people(text, orders):
    """Who is named of those that have given an order"""
    return {o.by for o in orders if o.by and o.by in text}


def says_which(text, orders, places):
    """Do these words say which orders?"""
    return bool(numbers(text)[0] or things_in(text) or _named(text, places) or people(text, orders)
                or re.search(rf'{LAST}|倒數|{NEXT}|{OTHERS}|{ALL_OF_THEM}|後面|急|{SEVERAL}', text, re.I))


def which(words, orders, places, others=(), by=''):
    """Of these orders (the first one is done first) the ones these words mean. others: the orders the rest of the sentence is about;
    by: who says it. 「剛剛那張」 is the last one this person has given, not the one the timetable has added since"""
    if re.search(rf'{OTHERS}|以外|之外', words, re.I) or re.search(ALL, words, re.I) and re.search(SPARED[0], words, re.I):
        spared = next((m.group(1) for p in SPARED if (m := re.search(p, words, re.I)) and says_which(m.group(1), orders, places)), None)
        kept = which(spared, orders, places, by=by).orders if spared else list(others)
        return Meant([o for o in orders if o not in kept], bool(spared or others))
    wanted, end = numbers(words)
    if wanted:
        if re.match(FROM_HERE, words[end:]):
            return Meant([o for o in orders if o.id >= wanted[-1]], False)          # with this one or without it?
        if re.match(UP_TO_HERE, words[end:]):
            return Meant([o for o in orders if o.id <= wanted[0]], False)
        return Meant([o for n in wanted for o in orders if o.id == n], True)
    things, spots, whose = things_in(words), [pid for _, _, pid in _named(words, places)], people(words, orders)
    found = [o for o in orders if (not things or o.thing in things) and (not spots or o.place in spots) and (not whose or o.by in whose)]
    if re.search(MINE, words):
        found = [o for o in found if not by or o.by == by]
        if not by:
            return Meant(found, False)                                              # nobody has said who is speaking
    if re.search(RUNNING, words):
        return Meant([o for o in found if o.state == 'running'], True)
    if re.search(r'不急|急[件單的]|最急|[很較]急(?=\s*[那這])', words):                    # 「最後那張比較急」 says something about it, not which one
        found = [o for o in found if o.urgent != ('不急' in words)]
    several = re.search(SEVERAL, words)
    n, every = number(re.match(rf'\s*({NUMBER})', several.group(0)).group(1)) if several else 0, re.search(f'{ALL}|{THOSE}', words, re.I)
    if re.search(rf'第\s*{NUMBER}\s*個', words):                                     # the second one that is left, or number 2?
        return Meant(found, False)
    if m := re.search(FROM_THE_END, words):
        n = number(m.group(1))
        here, given = (line[-n:][:1] if n <= len(found) else [] for line in (found, sorted(found, key=lambda o: o.id)))
        return Meant(here, here == given)                                          # the list on the page, or the order in which they were given?
    if re.search(LAST, words, re.I) and (n or not every):
        mine = [o for o in found if by and o.by == by] if re.search(JUST_NOW, words) else []
        last = sorted(mine or found, key=lambda o: o.id)[-(n or 1):]
        if re.search('最後', words) and (at_the_end := [o for o in found[-(n or 1):] if o not in last]):          # the end of the list on the page, or the last one given?
            return Meant([*at_the_end, *last], False)
        return Meant(last, len(last) == (n or 1) or not last)
    if re.search(NEXT, words):
        return Meant(found[:1], True)
    if n > 1 or several and not every:
        return Meant(found, len(found) == n)
    return Meant(found, bool(every or len(found) < 2 or re.search(BEHIND, words)))


KNOWN = (rf'{MINE}|' r'我|剛|[下點叫訂]的|單子?|訂單|張|號|筆|[那這些面]|的|得|了|掉|把|將|請|麻煩|幫[我忙]?|一下|吧|啦|囉|喔|哦|啊|呢|好|先|也|就|再|還|沒|有|要|想|可以|能|等待?|中|是|去|到|往|給|在|[下送做拿載帶搬運遞]|留著?|保留|不變|不動|照做?|照舊|'
         r'後面|不?急件?|謝謝|以外|之外|除了?|只|\b(?:orders?|please|the|of|them|for|to|all|except|but|and)\b|[\s，,。.、；;！!]')


def _not_understood(words, orders, places):
    """What is left of the words when everything that is known has been taken away: 「早上」 in 「早上的都取消」"""
    names = [n for p in places for n in (*p.zh, *p.en)] + [o.by for o in orders if o.by]
    known = '|'.join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.sub(rf'{known}|{THING}|{SEQUENCE}|{CANCEL}|{ALL}|{THOSE}|{OTHERS}|{LAST}|{NEXT}|{SEVERAL}|{KNOWN}', '', words, flags=re.I)


def _plain(text):
    """「第 6 張可以先做嗎？」 as 「第 6 張先做」, 「取消第 3 張好了」 as 「取消第 3 張」"""
    return re.sub(rf'((?:{CANCEL}|{FIRST}|{URGENT}|{CHANGE})[^，,。；;！!？?\n]*?)好了(?=\s*(?:[，,。；;！!\n]|$))', r'\1', re.sub(POLITE, r'\1', text), flags=re.I)


def _kind(clause):
    """What a part of the sentence wants to be done with orders that exist: cancel | first | None"""
    clause = _plain(clause)
    if re.search(ASK, clause, re.I) or re.search(WHY, clause, re.I):
        return None
    if re.search(CANCEL, clause, re.I):
        return 'cancel'
    wants_more = re.search(rf'[{CARRY}]|{NUMBER}\s*[{MEASURE}]|{THING}\s*[去到往](?!.*的)', clause, re.I) and not re.search(AN_ORDER, clause, re.I)          # 「先來兩個杯子」
    if re.search(FIRST, clause, re.I) and not wants_more:
        return 'first'
    return 'first' if re.search(URGENT, clause, re.I) and re.search(AN_ORDER, clause, re.I) and not wants_more else None


def parts(task, orders, places):
    """[[cancel | first, the words that say which orders]], one for each thing that is to be done"""
    out, before = [], ''
    for clause in clauses(turned_round(task, names_of(places))):
        kind, names_some = _kind(clause), says_which(clause, orders, places)
        if kind:
            needs_more = not names_some or re.search(OTHERS, clause, re.I)           # 「第 2 張，取消」, 「第 2 張照做，其他取消」
            if before and (needs_more or numbers(before)[0]):
                clause = f'{before}，{clause}'
            if names_some or before or not out or out[-1][0] != kind:               # 「第 3 張比較急，先做」 says it twice
                out.append([kind, clause])
            before = ''
        elif out and names_some and re.search(SAME, clause, re.I):                   # 「第 6 張也是」
            out[-1][1] += f'，{clause}'
        elif names_some and (re.search(AN_ORDER, clause, re.I) or not re.search(f'[{CARRY}]', clause)):
            before = f'{before}，{clause}' if before else clause
        elif re.search(SPARED[0], clause, re.I):
            before = clause
        else:
            before = ''
    if before and out and numbers(before)[0] and not numbers(out[-1][1])[0]:          # 「取消一張就好，第 3 張」
        out[-1][1] += f'，{before}'
    return out


def meant(task, orders, places, by=''):
    """[(cancel | first, Meant)]"""
    out = []
    for kind, words in parts(task, orders, places):
        ahead = re.search(AHEAD_OF, words) if kind == 'first' else None
        other = ahead and (ahead['before'] or ahead['than'])
        anchor = which(other, orders, places, by=by).orders if other and says_which(other, orders, places) else []
        found = which(words[:ahead.start()] if anchor else words, orders, places, [o for _, m in out for o in m.orders], by)
        if kind == 'cancel' and found.clear and len(found.orders) > 1 and not numbers(words)[0] and _not_understood(words, orders, places):
            found = Meant(found.orders, False)                   # it speaks of some of them only, in words nobody here knows
        elif kind == 'first' and len(found.orders) > 1 and not numbers(words)[0] and not re.search(ALL, words, re.I) and re.search(BEHIND, words):
            found = Meant(found.orders, False)                   # 「先做後面的」: all of them before the next one?
        elif kind == 'first' and len(found.orders) > 1 and not found.clear and says_which(words, orders, places) and not re.search(rf'一張|[那這]張|{NTH}', words):
            found = Meant(found.orders, True)                    # 「瓶子的先做」: all of them
        if anchor and found.clear and [o for o in orders if o not in found.orders][:1] != anchor[:1]:
            found = Meant(found.orders, False, f'只能排到最前面，不能排在第 {anchor[0].id} 張前面')
        out.append((kind, found._replace(words=words)))
    return out


def asks(task):
    task = _plain(task)
    return bool(re.search(ASK, task, re.I) or re.search(WHY, task, re.I))


CHANGE = rf'改\s*(?:成|為|到|去|放|[{CARRY}])|換\s*(?:成|到|去|[{CARRY}])|改(?!天)'
NAME = r'[^，,。；;！!？?是不]{1,8}'
SAID_WRONG = (rf'不是\s*(?P<old>{NAME})[\s，,。]*(?:而)?是說?\s*(?P<new>[^，,。！!？?]{{1,10}})', rf'是說?\s*(?P<new>{NAME})[\s，,。]*(?:而)?不是\s*(?P<old>{NAME})')
WRONG = r'[送寫說講打按下弄給點]錯了?[\s，,。]*(?:應該|其實|我要|要|是|送|到|去)*\s*(?P<new>[^，,。！!？?]{1,10})'          # 「第 2 張送錯了，應該是貨架」


def change(task, places):
    """(the words that say which order, the words that say what is new) or None"""
    def named(text):
        return bool(things_in(text)), bool(_named(text, places))
    for pattern in SAID_WRONG:
        m = re.search(pattern, task)
        if m and any(named(m['new'])) and named(m['new']) == named(m['old']) and not all(named(m['new'])):
            first = task[:m.start()]
            return first if numbers(first)[0] else f'剛剛{m["old"]}', f'改{m["new"]}'
    if (m := re.search(WRONG, task)) and any(named(m['new'])):
        first = task[:m.start()]
        return first if numbers(first)[0] or any(named(first)) else '剛剛', f'改{m["new"]}'
    m = re.search(CHANGE, task)
    new = re.split('[，,。；;]', task[m.start():])[0] if m else ''
    if m and (any(named(new)) or re.match(rf'[改換](?:成|為)?\s*[{CARRY}到去放]', task[m.start():])):
        return task[:m.start()].strip(), task[m.start():]
    return None


def mixed(task, places):
    """Another place for one order, and something else for a second one. Half of that would be worse than nothing, so it is asked back"""
    changes, others = 0, 0
    for clause in clauses(task):
        said = change(clause, places)
        if said and (numbers(said[0])[0] or re.search(AN_ORDER, said[0], re.I)):
            changes += 1
        elif _kind(clause):
            others += 1
    return changes > 1 or changes == 1 and others > 0


def replaces(correction, kinds, wanted):
    """「第 3 張取消，改成杯子」 is one order that changes, not one less. But 「第 3 張取消，改送瓶子到門口」 says everything about a new one"""
    return bool(correction) and kinds == ['cancel'] and not (wanted and re.search(r'[，,。；;]\s*$', correction[0]))


AGAIN = (rf'多\s*[{CARRY}來做]\s*{NUMBER}\s*[{MEASURE}張]|再\s*[{CARRY}做來跑下試]\s*[一1]\s*[次遍趟張份]|再\s*[{CARRY}來]\s*{NUMBER}\s*[{MEASURE}]|重[{CARRY}做跑來下](?!要)|重新\s*[{CARRY}做來下跑]|再一次|'
         r'\b(?:again|redo|retry|repeat)\b')
WAS_CANCELLED = r'(?:取消|刪)[掉過了]*的(?!\s*就?是)|被(?:取消|刪)|(?:取消|刪)錯'
AFTER_ALL = (rf'恢復|還原|[救撿]回|(?:{WAS_CANCELLED}).*(?:(?:還是?|又|都)要(?!\s*(?:取消|刪|不))|[{CARRY}做])|(?:不要|別)(?:取消|刪).*(?:還是?|又)要')          # 「剛剛取消的那張還是要」
LONG_AGO = r'昨[天晚日]|前天|上[週周]|上個?(?:星期|禮拜|月)|今早|早上|上午|中午|下午|晚上'


def again(task, past, places, by=''):
    """The orders (of the past ones) that are to be done once more; None when the sentence does not ask for that"""
    m, back = re.search(AGAIN, task, re.I), re.search(AFTER_ALL, task)
    if not (m or back) or re.search(r'[嗎?？]|不用|不要(?!取消)|不必|別(?!取消)', task):
        return None
    if re.search(LONG_AGO, task):
        return []                                      # the person has to say what it was
    if back or re.search(WAS_CANCELLED, task):
        past = [o for o in past if o.state == 'cancelled']
    elif re.search(FAILED, task, re.I):
        past = [o for o in past if o.state == 'failed']
    elif re.search(ALL_OF_THEM, task, re.I) and not numbers(task)[0]:
        past = [o for o in past if o.state in ('done', 'failed', 'cancelled')]          # not one more of each that still waits
    elif re.search(f'[{CARRY}]', m.group(0)) and not numbers(task)[0]:
        past = [o for o in past if o.thing] or past
    if re.search(r'[一同]樣的?(?:東西|物品|那個)?', task) and not numbers(task)[0]:
        found = [o for o in past if not things_in(task) or o.thing in things_in(task)]          # the place is where it goes now
    else:
        found = which(task, past, places, by=by).orders
    if numbers(task)[0] or re.search(ALL, task, re.I):
        return found
    return sorted([o for o in found if by and o.by == by] or found, key=lambda o: o.id)[-1:]
