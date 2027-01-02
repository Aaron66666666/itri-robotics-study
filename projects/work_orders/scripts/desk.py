"""The desk: turns a sentence into orders in the book, and reads them back.

The model understands the sentence and picks the tools. Nothing moves here: deliver, unload and go_to write an order into the book,
cancel_order and do_first change one. Code (1) compares each of them with the words of the sentence (wishes.py what is wanted where,
mentions.py which orders are meant), (2) sends the model back when something that was asked for is still missing, (3) writes the answer from what is in the book, never from what the model
says about it. Questions about the vehicle and the things are answered as in projects/arm_vehicle/scripts/carry_tools.py.
"""
from collections import Counter
from datetime import datetime
import queue
import re
import threading
import time
import traceback

from arm_numbers import ARM
from book import ASK, CANCELLED, DONE, FAILED, RUNNING, WAITING
from carry import Trouble
from carry_tools import CELL_PROMPT, THINGS_TEXT, CellSession, area_id, asks_about, cell_tools, report
from robot_agent.arm_tools import OBJECTS, mentioned
from robot_agent.loop import run_agent
from robot_agent.messages import Message
from robot_agent.tools import Tool, ToolRegistry
from robot_agent.vehicle_report import FactCheck
from robot_agent.vehicle_tools import _find, _named, requested_places
import followup
import mentions
import wishes
from words import CARRY, NUMBER, THING, URGENT, things_in, tidy

RULES = ('- deliver, unload and go_to only write an order into a book. The machines do the orders later, one after the other: do not wait '
         'for them and do not say that something has arrived.\n'
         '- One sentence may ask for several things. Call the tool once for each object and place, until everything the user asked for is in the book.\n'
         '- To cancel an order or to do it before the others, call cancel_order or do_first with its number.\n'
         '- For a question about the orders call list_orders.\n')
AGAIN = 3                # how often the model is sent back in one sentence without getting anything done
LEFT_OUT = '還有一件事沒有下單：'          # what it is told then
SOMETHING = '你說的東西'  # the model named it in English
NOT_NEEDED = r'不[用必]再?[回過]?[來去]'            # 「車子不用回來」 is no stop, 「不要過來」 may be one
CANNOT = r'交換|對調|互換|調換|倒過來|往後|延後|合併|暫緩|[換改調排].{0,4}順序'          # with orders: nobody here can do that, so the list of orders is no answer
BUTTONS = {'go_on': ('繼續', '接著做', '可以繼續了', '繼續做'), 'let_go': ('放開', '鬆開', '打開夾爪'), 'looked_at': ('看過了', '好了', '可以了'),
           'at_charger': ('放回充電站了', '推回充電站了')}
THE_REST = (r'(?:(?:剩下|剩餘|後面|接下來|之前|先前|剛剛|剛才|原[本來]|其[他餘]|今天|手上|所有|全部|還?沒做完|[那這]些)的?\s*)*(?:單子?|訂單|工作|事情?|任務|指令|命令|動作)?')
GO_ON = (r'(?:(?:好|可以|行|沒事|沒問題|嗯|那|ok|okay)[了啦的吧]?[\s，,。.！!]*)*(?:請|麻煩|你們?|大家|就|可以|要)*'          # 「好了可以繼續」, 「把剩下的做完」, nothing else
         rf'(?:[把將]?\s*{THE_REST}\s*(?:繼續|接著|恢復(?=工作|運作|作業|執行))(?:做|動|工作|跑|開|送(?:貨|東西)?|執行|進行|處理|運作|作業)?(?:下去|完)?(?:就[好行])?[了吧囉啦喔]*\s*{THE_REST}'
         rf'|把\s*{THE_REST}\s*(?:都|全部)?[做送跑弄]完)[了吧囉啦喔]*')
ALL_CLEAR = (r'(?:(?:(?!沒(?!事|問題)|[還尚不別等先但再在裡壞掉卡撞倒破漏痛夾]|危險|小心).){1,10}了'                       # besides 繼續: 「我看過了」, 「人走了」,
             r'|(?:好|可以|行|沒事|沒問題|沒關係|[多感謝]|麻煩|拜託|辛苦|請|你們?|大家|慢慢來|[順照按依]著?(?:單子?|順序)(?:來|做|送)?)*)[了啦吧囉喔啊\s]*')          # 「順著單子來」
LONGEST = 300                 # characters of one sentence. While Python compares words it does nothing else, and the time grows much faster than the length
OF_GOING_ON = r'繼續|接著[做動跑]|恢復(?:工作|運作|作業|執行)|開始[做動]|開始工作'
ABLE = (r'(?:系統|機器人?|手臂|這台|它)(?![^，。；]*(?:時候|幾點|為什麼|為何|怎麼|先|哪|誰|完|快|現在|單))[^，。；]{0,4}(?:能|會|可以)(?!議)[^，。；]*[嗎?？]')          # 「這系統能送瓶子嗎」
SAID = {'go_on': '好，繼續做。', 'let_go': '夾爪打開了。東西拿走之後說「看過了」。', 'looked_at': '手臂回到等待的位置了。要接著做請說「繼續」。',
        'at_charger': '位置對了。要接著做請說「繼續」。'}


class DeskSession(CellSession):
    """One sentence: what it says, and what became of it in the book. said: the words as they were said, task: without what was taken back"""

    def __init__(self, foreman, task, by, via, said=None):
        super().__init__(foreman.cell, Trouble)
        self.foreman, self.book, self.task, self.by, self.via, self.said = foreman, foreman.book, task, by, via, said or task
        places = tuple(self.places.values())
        self.wish, self.question = wishes.read(task, places), mentions.asks(task)
        self.named = {pid for _, pid in _find(task, places)}
        self.requested = requested_places(task, places, self.at())
        correction = None if re.search(mentions.AGAIN, task, re.I) else mentions.change(task, places)
        self.meant = mentions.meant(task, self.book.waiting() + self.book.all(ASK), places, by)
        self.new, self.cancelled, self.put_first, self.notes, self.strange, self.nowhere_named = [], [], [], [], set(), set()
        self.heard = []                      # what the model wanted to do and was not allowed to, as a sentence that says it clearly
        self.questions, self.place_list, self.correction = [], places, correction          # what the answer asks back (followup.py)
        self.asks, self.change, self.repeated, self.extra = asks_about(task), None, None, wishes.other_work(task)
        self.guessed = False                 # only the model takes it for a question about orders
        self.replaced = {}                   # {(thing, place id): [the orders that a new one with this thing and this place takes the place of]}
        self.fixed = []                      # was to be changed, but is being done or needs a person
        if mentions.replaces(correction, [kind for kind, _ in self.meant], self.wish.needed) and (len(self.meant[0][1].orders) == 1 or not things_in(correction[1])):          # 「門口的都取消，改送貨架」
            self.meant = []
        if not self.meant:
            self.change = self._change_of(correction, places)
        w, first = self.wish, {(o.thing, o.place) for kind, m in self.meant if kind == 'first' and m.clear for o in m.orders}
        if first & set(w.needed) and not re.search(wishes.ONE_MORE, task, re.I):          # 「第 4 張先做，把瓶子送包裝區」 says what order 4 is, and wants no second one
            self.wish = w._replace(needed=[p for p in w.needed if p not in first], allowed=w.allowed - first, steps=[p for p in w.steps if p not in first])
        now, w = self.book.running, self.wish
        if now and now.arrived and now.place in w.taken_from and not w.allowed:          # it is still on the vehicle there
            w = self.wish = w._replace(taken_from=set())
        if not (self.meant or self.change or self.question or w.needed or w.loose or w.drives or w.unclear):
            self._once_more(mentions.again(task, [o for o in self.book.all() if o.what != 'return'], places, by))

    def _wants(self, pairs=(), drives=(), count=None, nothing_for=()):
        """What the sentence says about another order decides, instead of its words alone"""
        self.wish = self.wish._replace(steps=[*pairs, *((None, p) for p in drives)], needed=list(pairs), allowed=set(pairs), loose=[], unsure=set(), unknown=set(), nothing_for=set(nothing_for), drives=list(drives), maybe=set(),
                                       count=count or {}, unclear='')

    def _change_of(self, said, places):
        """「瓶子改送貨架」, 「去包裝區的全部改送貨架」: the orders it may mean. When that is clear, new ones take their place"""
        if not said:
            return None
        alone = '車' in re.sub(wishes.TO_THE_VEHICLE, '', said[0])          # 「車子去門口那張」, not 「車子啊，把第 3 張…」
        meant = mentions.which(said[0], [o for o in self.open() if o.what != 'return' and (mentions.numbers(said[0])[0] or (o.what == 'go') == alone)], places, by=self.by)
        things, goals = things_in(said[1]), wishes._goals(said[1], places) or [pid for _, _, pid in _named(said[1], places)]
        if meant.clear and meant.orders and (things or goals):
            for old in meant.orders:
                new = things[0] if things and old.thing else old.thing, goals[0] if goals else old.place
                if old.state != WAITING:
                    self.fixed.append(old)
                elif new != (old.thing, old.place):
                    self.replaced.setdefault(new, []).append(old)
            self._wants([k for k in self.replaced if k[0]], [place for thing, place in self.replaced if not thing], {k: len(olds) for k, olds in self.replaced.items() if len(olds) > 1})
        elif meant.orders or mentions.numbers(said[0])[0]:
            self._wants(nothing_for=goals)
        return meant

    def _once_more(self, orders):
        """「第 2 張再做一次」: the same thing to the same place, or to the place that was said"""
        if orders is None:
            return
        self.repeated, w = orders, self.wish
        goals = sorted(w.nothing_for) or [None]
        times = Counter((o.thing, g or o.place) for o in orders for g in goals)
        more = next((n for (_, place), n in w.count.items() if place is None), 1)
        self._wants([k for k in times if k[0]], [place for thing, place in times if not thing], {k: n * more for k, n in times.items() if n * more > 1})

    # ---------- the tools ----------
    def thing(self, given):
        return super().thing(re.sub(r'(?<=[a-z]{3})s$', '', str(given or '').strip(), flags=re.I))          # 「bottles」

    def pair(self, thing, place):
        """(thing, place id) from the names the model uses. When it has made one of them up, 「packaging area」, and the sentence leaves only one
        order that fits the other name, it is that one: telling the model so does not always help"""
        t, pid = self.thing(thing), self.resolve(place)
        if (t is None) != (pid is None) and str(thing if t is None else place) not in self.task:
            have = [(o.thing, o.place) for o in self.new]
            left = [p for p in self.wish.steps if p[0] and p not in have and (p[0] == t or p[1] == pid)]
            return left[0] if len(left) == 1 else (t, pid)
        return t, pid

    def goal(self, place):
        """The same for a drive without a thing"""
        left = [p for t, p in self.wish.steps if not t and (None, p) not in [(o.thing, o.place) for o in self.new]]
        return self.resolve(place) or (left[0] if len(left) == 1 and place not in self.task else None)

    def deliver(self, object, place):  # noqa: A002 (the tool's argument name)
        thing, pid = self.pair(object, place)
        many = self.wish.count.get((thing, pid)) or self.wish.count.get((thing, None), 1)
        was_urgent = [o.urgent for o in self.replaced.get((thing, pid), [])] + [False] * many
        return self._written([self.foreman.order(thing, pid, self.by, self.via, urgent=self.wish.urgent or was_urgent[i], said=self.said) for i in range(many)])

    def go_to(self, place):
        return self._written([self.foreman.order(None, self.goal(place), self.by, self.via, urgent=self.wish.urgent, said=self.said)])

    def unload(self, area):
        aid, now = area_id(area), self.book.running
        if aid is None:
            return {'error': f"there is no area '{area}'; the areas are left 左邊, right 右邊, center 中間, near_robot 靠近機器人"}
        if self.loaded() is False and not (now and now.what == 'deliver'):
            self.notes.append('車上沒有東西，不用拿回來。')
            return {'error': 'nothing is on the vehicle; tell the user'}
        return self._written([self.foreman.bring_back(aid, self.by, via=self.via, said=self.said)])

    def _written(self, orders):
        self.new += orders
        for o in orders:
            old = next((x for x in self.replaced.get((o.thing, o.place), []) if x.state == WAITING and x not in self.cancelled), None)
            if old:
                self.foreman.cancel(old.id, by=self.by)
                self.cancelled.append(old)
        return {'written_down': True, 'order': [o.id for o in orders], 'note': 'the machines do it later; go on with what else the user asked for, or finish'}

    def stop(self):
        self.foreman.stop(self.by)
        self.notes.append('全部停下了。要接著做請說「繼續」。')
        return {'stopped': True}

    def cancel_order(self, number):
        return self._change(number, self.foreman.cancel, self.cancelled)

    def do_first(self, number):
        return self._change(number, self.foreman.first, self.put_first)

    def _change(self, number, what, done):
        try:
            what(int(number), by=self.by)
        except (ValueError, TypeError) as e:
            self.notes.append(f'{e}。')
            return {'error': str(e)}
        done.append(self.book[int(number)])
        return {'done': True, 'order': int(number)}

    def list_orders(self):
        if not self.question and not self.meant and not re.search(CANNOT, self.task):
            self.question = self.guessed = True
        return {'orders': [{'number': o.id, 'what': self.foreman.what(o), 'state': o.state, 'urgent': o.urgent} for o in self.open()],
                'done_today': len(self.today(DONE)), 'failed_today': len(self.today(FAILED))}

    # ---------- the book ----------
    def open(self):
        """The one being done, the ones that wait for an answer, then the others in the order in which they will be done"""
        return self.book.all(RUNNING, ASK) + self.book.waiting()

    def which_one(self, kind, orders, words=''):
        """(「要改哪一張？」, [what a short answer to it will mean]). words: 「改送貨架」"""
        word = {'cancel': '取消', 'first': '先做', 'change': '改'}[kind]
        return (f'有 {len(orders)} 張都符合：{and_so_on([self.foreman.name(o) for o in orders])}。要{word}哪一張？請說號碼。',
                [followup.which_order(kind, orders, self.place_list, self.by, lambda numbers: numbers + (words or word))])

    def ask_which(self, kind, orders, words=''):
        text, questions = self.which_one(kind, orders, words)
        self.questions += questions
        return text

    def today(self, state):
        day = datetime.now().strftime('%Y-%m-%d')
        return [o for o in self.book.all(state) if (o.ended or '').startswith(day)]

    # ---------- what is still missing ----------
    def missing(self):
        """[what the model has to be told], in Chinese because users speak Chinese to it"""
        out = []
        for kind, m in self.meant:
            if m.clear and kind == 'cancel':
                out += [f'請取消第 {o.id} 張單' for o in m.orders if o not in self.cancelled]
            elif m.clear:
                out += [f'請把第 {o.id} 張單排到最前面' for o in reversed(m.orders) if o not in self.put_first]
        have = [(o.thing, o.place) for o in self.new]
        first = [p for p in self.wish.steps if p not in have]
        return out + [f'請把{self.cell.zh(t)}送到{self.name(p)}' if t else f'請把車子開到{self.name(p)}' for t, p in first + [p for p in self.wish.missing(have) if p not in first]]

    def put_in_order(self):
        """「第 5 張和第 3 張先做」: 5 is done before 3, whichever of them the model has put in front first"""
        for kind, m in self.meant:
            if kind == 'first' and len(m.orders) > 1 and all(o in self.put_first for o in m.orders) and self.book.waiting()[:len(m.orders)] != m.orders:
                for o in reversed(m.orders):
                    self.book.first(o.id, self.by)


def desk_tools(s):
    """The tools the model knows from before, and three for the book"""
    nothing = {'type': 'object', 'properties': {}, 'required': []}
    number = {'type': 'object', 'properties': {'number': {'type': 'integer', 'description': 'the number of the order'}}, 'required': ['number']}
    return [*cell_tools(s),
            Tool('list_orders', 'Returns the orders in the book: number, what, state, and how many were done today.', nothing, lambda: s.list_orders()),
            Tool('cancel_order', 'Cancel ONE order that is in the book and has not been done yet.', number, lambda number: s.cancel_order(number)),
            Tool('do_first', 'Put ONE order that is in the book before all others.', number, lambda number: s.do_first(number))]


def prompt(s):
    lines = [f'{o.id}: {s.foreman.what(o)} ({ {RUNNING: "being done", ASK: "stopped, a person has to look", WAITING: "waiting"}[o.state]})' for o in s.open()]
    return CELL_PROMPT.replace('Rules:\n', 'Rules:\n' + RULES, 1) + '\n\nOrders in the book now:\n' + ('\n'.join(lines) or 'none')


def desk_policy(s):
    """Only what the sentence says goes into the book"""
    w = s.wish

    def wanted():
        pairs = ', '.join(f'{t} {s.cell.zh(t)} to {s.name(p)}' for t, p in sorted(w.allowed))
        return f'the user asked for: {pairs}' if pairs else 'the user did not ask for anything to be brought; just answer'

    def check(name, args):
        why = refused(name, args)
        if why:
            s.heard += [text for text in in_words(name, args) if text not in s.heard]
        return why

    def in_words(name, args):
        """What the model wanted, when the sentence names something of it: 「瓶子送到貨架」"""
        thing, pid, n = s.thing(str(args.get('object')).strip()), s.resolve(str(args.get('place')).strip()), str(args.get('number'))
        if name == 'deliver' and thing and pid not in (None, ARM) and (thing in things_in(s.task) or pid in s.named):
            return [f'{s.cell.zh(thing)}送到{s.name(pid)}']
        if name == 'go_to' and pid in s.named:
            return [f'車子開到{s.name(pid)}']
        if name in ('cancel_order', 'do_first') and n in [str(o.id) for o in s.open()]:
            return [f'取消第 {n} 張' if name == 'cancel_order' else f'第 {n} 張先做']
        return []

    def refused(name, args):
        if name in ('list_places', 'list_orders'):
            return None
        if name == 'stop':
            return f'the user did not say stop. {wanted()}' if s.question or s.meant or s.change or w.needed or w.loose or w.drives or re.search(NOT_NEEDED, s.task) else None
        if name in ('cancel_order', 'do_first'):
            return change(name, args)
        if name == 'unload':
            areas = mentioned(s.task)[1]
            if w.taken_from:
                return f'there is no arm at {"、".join(map(s.name, w.taken_from))}, and nothing of that is on the vehicle; tell the user'
            return ('the user did not ask to take anything off the vehicle' if not wishes.brings_back(s.task, s.place_list) else
                    None if area_id(args.get('area')) in areas or not areas else f"the user did not name the area '{args.get('area')}'")
        if name == 'deliver':
            return deliver(str(args.get('object')).strip(), str(args.get('place')).strip())
        if name == 'go_to':
            return drive(str(args.get('place')).strip())
        return f'there is no tool {name}'

    def nowhere(place):
        if s.meant or s.change:              # 「移到最前面」
            return f"'{place}' is no place here. {wanted()}"
        if place in s.task and place not in s.cell.zh(ARM) and not re.match(wishes.NOT_A_PLACE, place):
            s.nowhere_named.add(place)
        elif w.allowed or w.drives:          # the model has made it up, or translated it
            return f"there is no place '{place}'. " + (wanted() if w.allowed else f'the user wants the vehicle to go to {"、".join(map(s.name, w.drives))}')
        return f"there is no place '{place}'; the places are {s.names()}. Do not use another place instead; go on with what else the user asked for, or finish"

    def too_early(one, all_of_them):
        """「瓶子送貨架，杯子先送門口」: what the person wants first goes into the book first, or it is done last"""
        have = [(o.thing, o.place) for o in s.new]
        before = [p for p in all_of_them[:all_of_them.index(one)] if p not in have] if one in all_of_them else []
        return before and f'the user wants something else before that: {before[0][0] or "the vehicle"} to {s.name(before[0][1])}. Do that one first'

    def deliver(given, place):
        thing, pid = s.pair(given, place)
        if thing is None:
            s.strange.add(given if given and given in s.task else SOMETHING)
            return f"the arm cannot handle '{given}', only {THINGS_TEXT}. Go on with what else the user asked for, or finish"
        if pid is None:
            return nowhere(place)
        if any((o.thing, o.place) == (thing, pid) for o in s.new):
            return 'this is in the book already; go on with what else the user asked for, or finish'
        if w.either and s.new:
            return 'one of them is enough, and it is in the book already; finish'
        if pid == ARM:
            return f'the {thing} is taken from the table of the arm; it cannot be brought there'
        if early := too_early((thing, pid), w.steps):
            return early
        if (thing, pid) in w.allowed or (thing in w.unsure and pid in s.named and pid not in w.avoided and '充電' not in s.name(pid)):          # only the vehicle goes to the charger
            return None
        return wanted()

    def drive(place):
        pid = s.goal(place)
        if pid is None:
            return nowhere(place)
        if any((o.thing, o.place) == (None, pid) for o in s.new):
            return 'this is in the book already; go on with what else the user asked for, or finish'
        if pid in w.drives:
            return too_early((None, pid), w.steps) or None
        if pid in w.nothing_for:
            return f'the user wants something brought to {s.name(pid)}, but the arm can only handle {THINGS_TEXT}. Do not send the empty vehicle; finish'
        if any(p == pid for _, p in w.allowed):
            return f'go_to only drives. To bring an object to {s.name(pid)} call deliver: {wanted()}'
        if pid in w.maybe and pid in s.requested and pid not in w.avoided and not (w.unsure or w.allowed) and not (s.question or s.meant or s.change or s.repeated):
            return None
        return f'the user did not ask the vehicle to go to {s.name(pid)}. {wanted()}'

    def change(name, args):
        parts = [m for kind, m in s.meant if kind == {'cancel_order': 'cancel', 'do_first': 'first'}[name]]
        if not parts:
            return f'the user did not ask for that. {wanted()}'
        number, fits = args.get('number'), [o.id for m in parts for o in m.orders if m.clear]
        if str(number) in map(str, fits):
            return None
        if any(not m.clear for m in parts):
            return f'it is not clear which order the user means ({[o.id for m in parts for o in m.orders if not m.clear]}), the user has to say it; do nothing'
        now = s.book.running
        if now and str(number) == str(now.id):
            return 'this one is being done; the user has to say stop first'
        return f'the user means order {fits}' if fits else 'no such order is in the book; tell the user'
    return check


class SentBack:
    """The model, but when it wants to finish although something is missing, it is told so and goes on. Only the times that help nothing are counted"""

    def __init__(self, model, session):
        self.model, self.session, self.name, self.left, self.least = model, session, model.name, AGAIN, float('inf')

    def chat(self, messages, tools):
        reply = self.model.chat(messages, tools)
        while not reply.tool_calls and (missing := self.session.missing()):
            if len(missing) < self.least:
                self.left, self.least = AGAIN, len(missing)
            if not self.left:
                break
            self.left -= 1
            messages += [reply, Message('user', f'{LEFT_OUT}{missing[0]}。')]
            reply = self.model.chat(messages, tools)
        return reply


# ---------- the answer ----------
CAN_DO = '可以說「杯子送門口」「第 3 張取消」「第 3 張先做」「第 3 張改送貨架」「還有幾張沒做？」。'
# The model says that something was done, or will be. Only looked for when nothing at all was written into the book
CLAIMS = (r'已(?!知)|(?:取消|刪除?|改|換|加|排|安排|更新|調整|記|處理|完成|下單|倒過來|對調|送|拿)(?:好|成|到|完|掉)?了|[會將](?:為您|幫[您你])?(?:把|送|拿|改|取消|安排|處理|晚|先|盡快|立即|馬上)|正在(?:為|幫|送|處理|安排)|'
          r'\b(?:cancell?ed|changed|added|updated|done|scheduled|will|going to)\b')


def and_so_on(texts, most=6):
    return '、'.join(texts[:most]) + (f'…等 {len(texts)} 張' if len(texts) > most else '')


def one_order(s, o):
    f = s.foreman
    todo = s.book.waiting()
    before = todo.index(o) + bool(s.book.running) if o in todo else 0
    return f.name(o) + {RUNNING: f'正在做：{f.doing()}', WAITING: '還沒開始' + (f'，前面還有 {before} 張' if before else ''), ASK: f'做到一半停了：{o.why}',
                        DONE: f'做完了（{(o.ended or "")[11:16]}），{o.why}', FAILED: f'沒有做成：{o.why}', CANCELLED: '取消了'}[o.state] + '。'


def overview(s):
    f, now, todo, asked = s.foreman, s.book.running, s.book.waiting(), s.book.all(ASK)
    n = len(todo) + len(asked) + bool(now)
    parts = ([f'正在做{f.name(now)}，{f.doing()}'] if now else []) + [f'{f.name(o)}做到一半停了，等人確認' for o in asked]
    parts += [('接著是' if parts else '') + and_so_on([f.name(o) for o in todo])] if todo else []
    done, failed = s.today(DONE), s.today(FAILED)
    return ((f'還有 {n} 張沒做完：' + '；'.join(parts) + '。' if n else '現在沒有單子要做。')
            + f'今天做完 {len(done)} 張' + (f'，{len(failed)} 張沒有做成' if failed else '') + '。')


def how_it_stands(s):
    """The answer to a question about orders, from the book: about one of them by its number, about those that failed, about a thing, or all"""
    every, numbers, things = s.book.all(), mentions.numbers(s.task)[0], set(things_in(s.task))
    whose = mentions.people(s.task, every)
    fits = [o for o in every if (not things or o.thing in things) and (not s.named or o.place in s.named) and (not whose or o.by in whose)]
    there = [o for o in s.open() if o in fits] if s.named or whose else []
    if numbers:
        text = ''.join(one_order(s, s.book[n]) if n in s.book.orders else f'沒有第 {n} 張單。' for n in numbers[:6])
        text += ''.join(f'是{s.book[n].by or "沒有留名字的人"} {s.book[n].ordered[11:16]} 下的。' for n in numbers if len(numbers) == 1 and n in s.book.orders)
    elif re.search(mentions.FAILED, s.task, re.I):
        failed = [o for o in s.today(FAILED) if o in fits]
        text = ''.join(one_order(s, o) for o in failed[-6:]) or '今天沒有做不成的單。'
    elif things:
        zh, done = '和'.join(s.cell.zh(t) for t in sorted(things)), [o for o in s.today(DONE) if o in fits]
        text = f'今天送完 {len(done)} 個{zh}。' if re.search('幾|多少', s.task) else ''
        text += ''.join(one_order(s, o) for o in [o for o in s.open() if o in fits][:6] or sorted(fits, key=lambda o: o.ended or '')[-1:]) or f'沒有{zh}的單。'
    elif there:                                                  # 「門口的那張好了沒」, 「林的單還有幾張」
        text = (f'還有 {len(there)} 張：' if whose else '') + ''.join(one_order(s, o) for o in there[:6])
    else:
        text = overview(s)
    return text + (f'現在是停住的：{s.book.paused}。' if s.book.paused else '')


def twins(s):
    """「最急的是瓶子到包裝區」 may speak of the order that waits already: whoever said it can see that there are two now"""
    if s.change or s.repeated is not None or re.search('再|又|多|另外|加', s.task):
        return ''
    old = [next((x for x in s.book.waiting() if x not in s.new and (x.thing, x.place) == pair), None) for pair in dict.fromkeys((o.thing, o.place) for o in s.new if o.thing)]
    return ''.join(f'第 {x.id} 張也是{s.foreman.what(x)}，這次是另外加的。' for x in old if x)


def not_changed(s, kind, m):
    """What the user reads about orders that were to be cancelled or put first, as far as that was not done"""
    f, now, word, out = s.foreman, s.book.running, {'cancel': '取消', 'first': '先做'}[kind], ''
    done = s.cancelled if kind == 'cancel' else s.put_first
    if m.why:
        return f'{m.why}，沒有改。要讓它最先做，請說「{f.name(m.orders[0]).split("（")[0]}先做」。'
    if not m.clear and m.orders:
        return s.ask_which(kind, m.orders)
    numbers = mentions.numbers(m.words)[0]
    runs = now and '後面' not in m.words and mentions.which(m.words, [now], tuple(s.places.values())).orders          # the words fit this one as well
    if runs and not m.orders:
        out = f'{f.name(now)}正在做。' + ('要取消請先說「停」。' if kind == 'cancel' else '')
    elif runs and kind == 'cancel' and re.search(f'{mentions.ALL}|{mentions.OTHERS}', m.words):
        out = f'正在做的{f.name(now)}會做完，要取消請先說「停」。'
    gone = [n for n in numbers if n not in [o.id for o in m.orders] and not (now and n == now.id)]
    if gone and not re.search(f'{mentions.OTHERS}|以外|之外|{mentions.ALL_OF_THEM}', m.words):
        out += f'沒有第 {"、".join(map(str, gone))} 張單在等。'
    elif not m.orders and not runs and not done and not s.new:
        things = '和'.join(s.cell.zh(t) for t in things_in(m.words))
        return out + (f'沒有在等的{things}的單，不會送。' if things and kind == 'cancel' else f'沒有可以{word}的單。' + overview(s))
    return out + (overview(s) if gone and not m.orders and not runs and len(s.meant) == 1 else '')


def what_it_can_do(s):
    return (f'車子可以去{s.names()}。手臂可以把桌上的杯子或瓶子放到車上，送過去給人拿。一句話可以說好幾件事，'
            '也可以問「還有幾張沒做」，或說「第 3 張取消」「第 3 張先做」。')


def goes_on(text, places):
    """「繼續吧，順著單子來」. Not 「繼續，但第 2 張不要做」 and not 「我的手還在裡面，繼續」: when it is not clear that all is well, nothing moves"""
    clauses = mentions.clauses(text)
    left = [re.sub(URGENT, '', c) for c in clauses if not re.fullmatch(GO_ON, c, re.I)]
    return bool(re.fullmatch(GO_ON, text, re.I)) or len(left) < len(clauses) and not re.search('[嗎呢?？]', text) and all(
        re.fullmatch(ALL_CLEAR, c, re.I) and not _named(c, places) and not re.search(rf'{THING}|{NUMBER}', c, re.I) for c in left)


def answer(s, said, raw=''):
    """What the user reads. said: the model's own words after the check of facts, used only when the sentence was not about orders; raw: before it"""
    f, w, lines = s.foreman, s.wish, []
    if s.new:
        first, ahead = s.new[0], s.open()
        before = ahead.index(first) if first in ahead else 0
        urgent = [o for o in s.new if o.urgent and o.what != 'return']
        lines.append(f'收到{"急件 " if urgent == s.new else " "}{len(s.new)} 張：' + and_so_on([f'第 {o.id} 張 {f.what(o)}' + ('（急件）' if o in urgent and urgent != s.new else '') for o in s.new]) + '。')
        lines.append(f'現在是停住的（{s.book.paused}），說「繼續」才會做。' if s.book.paused else f'前面還有 {before} 張。' if before else '')
        lines.append(twins(s))
    if s.replaced and s.new:
        lines.append(f'{f.name(s.cancelled[0])}換成這張了。' if len(s.cancelled) == 1 else f'第 {"、".join(str(n) for n in sorted(o.id for o in s.cancelled))} 張換成這些了。')
    elif s.cancelled:
        lines.append(f'取消了 {len(s.cancelled)} 張：' + and_so_on([f'第 {o.id} 張 {f.what(o)}' for o in s.cancelled]) + '。')
        if re.search('(?:先|暫時)(?:不|別)', s.task):
            lines.append(f'要的時候說「第 {s.cancelled[-1].id} 張再做一次」。')
    if s.put_first:
        lines.append('、'.join(f.name(o) for o in s.put_first) + '排到最前面了' + ('，現在這張做完就做' if s.book.running else '') + '。')
    lines += [not_changed(s, kind, m) for kind, m in s.meant]
    if s.change and not s.change.clear and len(s.change.orders) > 1:
        lines.append(s.ask_which('change', s.change.orders, s.correction[1]))
    lines += [f'{f.name(o)}正在做，要改請先說「停」。' if o.state == RUNNING else f'{f.name(o)}做到一半停了，不能改。可以取消它，再下一張新的。' for o in s.fixed]
    if s.change is not None and not s.change.orders and not s.new:
        numbers = mentions.numbers(s.task)[0]
        lines.append(f'沒有第 {numbers[0]} 張單在等，沒有改。' if numbers else '沒有在等的單符合你說的，沒有改。')
    if s.repeated == []:
        numbers = mentions.numbers(s.task)[0]
        lines.append(f'沒有第 {numbers[0]} 張單，沒有下單。' if numbers else '沒有可以再做一次的單。請說送什麼到哪裡，例如「杯子送到貨架」。')
    if w.taken_from:
        spot, zh = '、'.join(s.name(p) for p in w.taken_from), '或'.join(s.cell.zh(t) for t in things_in(s.task))
        lines.append(f'{spot}那裡沒有手臂，拿不到那裡的{zh}，所以沒有下單。手臂只能拿它自己桌上的。要從桌上送一個過去，請說「{zh}送到…」。')
    if w.undecided and not s.new and not s.meant:
        lines.append('好，還沒有下單，想好了再告訴我。')
    lines += dict.fromkeys(n for n in s.notes if not s.meant)
    strange, nowhere = sorted(w.unknown | (s.strange - {SOMETHING})) or sorted(s.strange), sorted(w.nowhere | s.nowhere_named)
    if strange:
        lines.append(f'手臂只會拿{"和".join(s.cell.zh(t) for t in OBJECTS)}，不會拿{"、".join(strange)}，這個沒有下單。')
    elif w.nothing_for and not s.change:
        spots = [s.name(p) for p in sorted(w.nothing_for)]
        lines.append(f'要送什麼到{"、".join(spots)}？手臂只會拿{"和".join(s.cell.zh(t) for t in OBJECTS)}。這個還沒有下單。')
        s.questions.append(followup.what(spots, s.place_list, w.urgent))
    if nowhere:
        lines.append(f'清單上沒有{"、".join(nowhere)}，這個沒有下單。可以去的地方：{s.names()}。')
    if s.extra and (s.new or not (s.meant or s.change)):
        lines.append(f'「{s.extra}」我不會做，只會把東西送過去。' + ('做到哪裡，網頁上看得到。' if re.search('通知|告訴|提醒|叫|[說講]$', s.extra) else ''))
    else:
        unsure = sorted(w.unsure - {o.thing for o in s.new}, key=[*things_in(s.task), *sorted(OBJECTS)].index)
        if unsure and not nowhere and (s.new or not s.named or not s.heard) and not (s.meant or s.question or s.change or s.repeated) and re.search(f'[{CARRY}要]', s.task):
            lines.append(f'{"和".join(s.cell.zh(t) for t in unsure)}要送到哪裡？' + ('這個還沒有下單。' if s.new else f'還沒有下單。可以去的地方：{s.names()}。'))
            many = [(w.count.get((t, None), 1), s.cell.zh(t)) for t in unsure]
            s.questions.append(followup.where('和'.join(f'{n} 個{zh}' if n > 1 else zh for n, zh in many), s.place_list, w.urgent))
    told = [*w.unknown, *s.strange, *nowhere, *mentions.people(s.task, s.book.all())]
    left = [words for words in dict.fromkeys(wishes.unused(s.task, tuple(s.places.values()))) if not any(t in words or words in t for t in told)]
    if left and (s.new or s.cancelled or s.put_first):
        lines.append('、'.join(f'「{words}」' for words in left) + '我沒有照做。')
    if missing := s.missing():
        lines.append('還沒有下單的：' + '、'.join(re.sub('^請(?:把)?', '', m).replace('送到', ' → ').replace('開到', ' → ') for m in missing) + '。請再說一次。')
    if s.question and not s.new:
        lines.append(('我只知道單子的狀況：' if s.guessed else '') + how_it_stands(s))
    text = ''.join(lines)
    if text:
        return text
    if s.asks == {'able'}:
        return what_it_can_do(s)
    if 0 < len(s.heard) < 4 and not s.asks:
        s.questions += [followup.offered(s.heard[0])] if len(s.heard) == 1 else []
        return f'這句話我不確定，所以什麼都沒有做。如果是要「{"」或「".join(s.heard)}」，請{"回答「對」，或" if s.questions else ""}照這樣再說一次。'
    if mentions.numbers(s.task)[0] or re.search(mentions.AN_ORDER, s.task, re.I):
        return ('這個我不知道' if re.search('[嗎?？]', s.task) else '這個我還不會做') + '，單子沒有改。' + CAN_DO
    if re.search(CLAIMS, raw or said, re.I) and not s.asks and not re.search(f'[嗎?？]|{wishes.ASKS}', s.task, re.I):
        return '這句話我沒有照做任何事，單子也沒有改。' + CAN_DO
    return report(s, said, 0)


class Desk:
    """One sentence after the other. 停 and the words of the buttons need no model and never wait"""

    def __init__(self, foreman, load_model, say=print, wait=False):
        """load_model: a function, or None for only the words that need no model; wait: load it now, not beside the work"""
        self.foreman, self.load, self.say, self.model, self.why_not = foreman, load_model, say, None, '語言模型還在準備，請等一下再說，或先用網頁的按鈕下單。'
        self.one_at_a_time, self.on_event, self.session, self.asked = threading.Lock(), None, None, {}          # {who: what was asked back}
        self.typed, self.pressed = queue.Queue(), queue.Queue()            # sentences, and the words of the buttons
        if load_model is None:
            self.why_not = '這次沒有開語言模型，請用網頁的按鈕下單。'
        elif wait:
            self._get_model()
        else:
            threading.Thread(target=self._get_model, daemon=True).start()
        for line in (self.typed, self.pressed):
            threading.Thread(target=self._read, args=(line,), daemon=True).start()

    def _get_model(self):
        try:
            self.model = self.load()
        except Exception as e:  # noqa: BLE001 - without the model the buttons and the other programs still work
            self.why_not = f'語言模型不能用（{type(e).__name__}: {e}），請用網頁的按鈕下單。'

    def type(self, text, by=''):
        """From the keyboard: does not wait for the answer, so that 停 is heard meanwhile"""
        word = self._without_model(tidy(text, self.foreman.cell.site.places))
        if word == 'stop':
            self.say(self.hear(text, by))
        elif text.strip():
            (self.pressed if word else self.typed).put((text, by))          # 「看過了」 moves the arm for some seconds

    def _read(self, line):
        while True:
            self.say(self.hear(*line.get()))

    def _without_model(self, text):
        bare = re.sub(r'[\s。！!，,.]+$', '', text.strip())
        if wishes.brake(text, self.foreman.cell.site.places):
            return 'stop'
        return next((b for b, words in BUTTONS.items() if bare in words), 'go_on' if len(bare) <= LONGEST and goes_on(bare, self.foreman.cell.site.places) else None)

    def _besides_the_stop(self, text):
        """「停！第 3 張取消」: stopping comes first and needs no model. What else was asked for must not get lost without a word"""
        places = self.foreman.cell.site.places
        rest = '，'.join(c for c in mentions.clauses(text) if not wishes.brake(c, places))
        w = wishes.read(rest, places)
        return rest if mentions.parts(rest, (), places) or w.needed or w.loose or w.drives else ''

    def hear(self, text, by='', via='chat'):
        """The answer. Whatever goes wrong with one sentence, the next one is still heard"""
        try:
            return self._hear(text, by, via)
        except Exception as e:  # noqa: BLE001 - a mistake in the program
            traceback.print_exc()
            return f'處理這句話的時候程式出錯了（{type(e).__name__}）。請先看單子有沒有改到，再換個說法，或用網頁的按鈕。'

    def _hear(self, text, by, via):
        text = tidy(text.strip(), self.foreman.cell.site.places)
        button = self._without_model(text)
        if not text:
            return '沒有聽到內容。'
        if button == 'stop':
            self.foreman.stop(by)
            left = self._besides_the_stop(text) if len(text) <= LONGEST else ''
            return '全部停下了。要接著做請說「繼續」。' + (f'「{left}」還沒有處理，請再說一次。' if left else '')
        if len(text) > LONGEST:
            return f'這句話太長了（{len(text)} 個字，最多 {LONGEST} 個），沒有處理。請分開說。'
        cell = self.foreman.cell
        if button == 'go_on' and not (self.foreman.book.paused or cell.halted or cell.hand_full):
            return '現在沒有停住，照常在做。'
        if button:
            try:
                getattr(self.foreman, button)(by=by)
                return SAID[button]
            except Trouble as e:
                return f'{e}。'
        if self.model is None:
            return self.why_not
        with self.one_at_a_time:
            answer = self._understand(text, by, via)
        paused = self.foreman.book.paused
        if paused and '說「繼續」' not in answer:                       # nobody shall wait for machines that wait for them
            answer += ('' if re.search('[。！？!?]$', answer) else '。') + ('' if '停住的' in answer else f'現在是停住的：{paused}。')
            answer += f'要接著做請{"只" if re.search(OF_GOING_ON, text) else ""}說「繼續」。'          # said in words that were not taken for it, or not alone
        return answer

    def _understand(self, text, by, via):
        """What only means something after the last answer of the desk, 「第 2 張」 or 「不對，是貨架」, becomes a whole sentence first"""
        said, asked = text, self.asked.pop(by, None)
        whole = asked and asked.whole(text)
        if isinstance(whole, followup.Back):
            answer, questions = whole
        else:
            if whole:
                text, said = whole, f'{asked.said}（{text}）'
            answer, questions = self._carry_out(text, by, via, said)
        leave = '' if not questions else followup.NEVER_MIND if '要取消哪一張' in answer else f'{followup.NEVER_MIND}|{followup.NEITHER}'
        if not isinstance(whole, followup.Back):
            questions = questions + self._read_back()
        if questions:
            self.asked[by] = followup.Asked(time.monotonic(), said, questions, leave)
        return answer

    def _read_back(self):
        """The orders the last sentence has written down: 「不對，是貨架」 is about them"""
        s = self.session
        new = [o for o in s.new if o.what != 'return'] if s else []
        return [followup.corrected(new, s.place_list, lambda orders, words: s.which_one('change', orders, words))] if new else []

    def _carry_out(self, text, by, via, said):
        """(the answer, the questions in it)"""
        places, self.session = tuple(self.foreman.cell.site.places), None
        text = wishes.settled(text, places)
        if text is None:
            return '這句話前後不一樣，我不確定最後要的是哪一個，所以沒有照做。請把要的再說一次。', []
        if choice := wishes.open_choice(text, places):
            return f'「{choice}」要哪一個？這句話還沒有下單。', [followup.one_of(text, choice, places)]
        if mentions.mixed(text, places):
            return '一句話只能改一張單，也不能同時做別的，所以這句沒有照做。請分開說，例如「第 2 張改送貨架」。', []
        s = self.session = DeskSession(self.foreman, text, by, via, said)
        w = s.wish
        if re.search(ABLE, text) and not (s.meant or s.change or w.drives or any(p != ARM for _, p in w.allowed)):
            return what_it_can_do(s), []
        if w.unclear:
            return f'「{w.unclear}」是幾個？請說清楚每個地方要幾個，一次最多 {wishes.MOST} 個。這句話還沒有下單。', [followup.how_many(text, w.unclear)]
        if not s.meant and not s.question and (w.needed or w.loose or w.drives or w.unsure or w.nothing_for or w.nowhere) and (word := wishes.not_now(text)):
            return (f'這句有「{word}」。我還不會等時間或條件，只會現在就排進去，所以沒有下單。要現在送，請只說送什麼到哪裡，例如「杯子送到貨架」。'
                    '每天固定時間的單，還有空了就補的單，寫在 rules.json。'), []
        check = FactCheck(text, s)

        def on_event(kind, data):
            check.hear(kind, data)
            if self.on_event:
                self.on_event(kind, data)
        r = run_agent(SentBack(self.model, s), ToolRegistry(desk_tools(s)), prompt(s), text, max_turns=14, on_event=on_event, policy=desk_policy(s))
        if r.stop_reason == 'model_error' and not s.new:
            return '語言模型沒有回應，這句話沒有處理。請再說一次，或用網頁的按鈕下單。', []
        s.put_in_order()
        said = check(r.final_text)[0] if r.stop_reason == 'final' else '我沒有聽懂，請換個說法。'
        self.said_by_model = r.final_text
        return answer(s, said, r.final_text), s.questions

