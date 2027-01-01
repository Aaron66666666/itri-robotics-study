"""The language side: two more tools for the model, and what code checks before they run.

The vehicle's tools, prompt and safety rules are ai-agent's own, used unchanged. New are
  deliver(object, place)   the arm puts the object on the vehicle, the vehicle brings it there
  unload(area)             the vehicle comes to the arm, which puts what is on the tray on its table
The model was never trained with these two; it only sees their descriptions.
"""
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(Path(__file__).resolve().parent), str(REPO / 'ai-agent')]
from arm_numbers import ARM, ON_TABLE  # noqa: E402
from robot_agent.arm_tools import AREAS, OBJECTS, area_of, mentioned  # noqa: E402
from robot_agent.tools import Tool  # noqa: E402
from robot_agent.vehicle_tools import (VEHICLE_SYSTEM_PROMPT, VehicleSession, avoided_places, build_vehicle_tools,  # noqa: E402
                                       requested_places, vehicle_policy)

CAN = '(list_places), drive to one place (go_to) and stop (stop).'
CAN_MORE = ('(list_places), drive to one place (go_to) and stop (stop). A robot arm stands at one of the places: it can put an object '
            'from its table on the vehicle, which then brings it to a place (deliver), and it can take the object off the vehicle '
            'again (unload).')
RULES = ('- To bring an object somewhere, call deliver once: it does the loading and the driving. Do not call go_to for it as well.\n'
         '- To get the object back from the vehicle, call unload once with the area of the table.\n')
flat = ' '.join(VEHICLE_SYSTEM_PROMPT.split('\n\nRules:')[0].split())
assert CAN in flat, 'the prompt of ai-agent has changed: look at CAN above'
CELL_PROMPT = flat.replace(CAN, CAN_MORE) + '\n\nRules:\n' + RULES + VEHICLE_SYSTEM_PROMPT.split('Rules:\n', 1)[1]


THINGS_TEXT = ', '.join(f'{n} {zh[0]}' for n, (_, _, zh) in OBJECTS.items())          # cup 杯子, bottle 瓶子
AREAS_TEXT = ', '.join(f'{a} {zh[0]}' for a, (_, zh) in AREAS.items())                 # left 左邊, right 右邊 ...


def area_id(given):
    """The area meant by any of its names: 'left', '左邊', '桌子左邊'; None when there is no such area, or more than one"""
    text = str(given or '').strip().lower()
    found = {a for a, (_, zh) in AREAS.items() if a in text.replace(' ', '_') or any(z in text for z in zh)}
    return found.pop() if len(found) == 1 else None


SOMETHING = '東西，但是不知道是什麼'          # the scale feels it, and it was there before the program started


# ---- what the sentence says about a thing and a place
def _any(names):
    return '(?:' + '|'.join(re.escape(n) if re.search('[^a-z ]', n, re.I) else rf'\b{n}\b' for n in sorted(names, key=len, reverse=True)) + ')'


NAMED = _any([n for o, (_, _, zh) in OBJECTS.items() for n in (o, *zh)])
SAME = '[^，。；,.;!?！？]'           # anything inside one clause
BRING = r'(?:[送拿載帶搬運遞]|\b(?:take|bring|carry|deliver|send|move)\b)'
NEED = r'(?:要|缺|\b(?:needs?|wants?)\b)'
TOLD_NOT = r'不要|別(?!人)|不用|不必|不需要|先不|暫時不|不准|不可以|\b(?:not|don.?t|never)\b'
ASKED = r'[?？嗎呢]|哪|誰|多少|幾|什麼|是不是|有沒有'
BACK = (r'卸|歸位|清空|還給|歸還|[拿送載搬收帶取]回|[拿搬取]下|收[起好]|[放擺](?!(?:到|在|上)?車)|[到去回在]\S{0,3}桌'
        r'|\b(?:bring|take|carry|get|put)\b.{0,20}\b(?:back|off)\b|\bunload\b|\bput\b.{0,30}\btable')


def already(task, place):
    """「我剛剛把瓶子送到貨架了」 tells what has happened"""
    return bool(re.search(f'(?:已經?|剛剛?|剛才){SAME}{{0,12}}{_any((*place.zh, *place.en))}{SAME}{{0,2}}了', task, re.I))


def wants_it_back(task):
    """Is something to be taken off the vehicle? In a part of the sentence without 不要: 「不用送了，拿回來」, 「不要放左邊，放右邊」"""
    parts = re.split('[，。；,.;!！?？]|但是?|可是', task)
    return any(re.search(BACK, part, re.I) and not re.search(TOLD_NOT, part, re.I) for part in parts)


def goes_there(task, place, requested):
    """Does the user want a cup or a bottle at this place? 「瓶子麻煩載去包裝區」, 「貨架需要一個瓶子」; not 「去貨架拿瓶子」"""
    there = _any((*place.zh, *place.en))
    if re.search(TOLD_NOT, task, re.I) or already(task, place) or (re.search(ASKED, task) and place.id not in requested):
        return False
    return any(re.search(pattern, task, re.I) for pattern in (
        f'{NAMED}{SAME}{{0,12}}{BRING}{SAME}{{0,8}}{there}',                                        # 把瓶子送到貨架
        f'{NAMED}[^。；]{{0,8}}(?:車上|上車)[^。；]{{0,8}}{BRING}{SAME}{{0,8}}{there}',                  # 瓶子放到車上，載去門口
        f'{BRING}{SAME}{{0,12}}{NAMED}{SAME}{{0,12}}{there}',                                       # Take the cup to the shelf
        f'{there}{SAME}{{0,8}}{NEED}{SAME}{{0,8}}{NAMED}'))                                         # 貨架需要一個瓶子


def cannot_take(task):
    """椅子 in 「把椅子搬到貨架」: something to be carried that the arm has no setting for"""
    found = re.search('(?:把|將)([^，。；送拿載帶搬運放裝開]{1,8})[送拿載帶搬運放裝]', task)
    return found.group(1) if found and not mentioned(task)[0] and not re.search('東西|它|車|這|那[個些樣]', found.group(1)) else None


def asks_about(task):
    """What a question is about, as far as scale and camera can answer it: things, 'tray', 'table'; or 'able': what can you do?"""
    if not re.search(ASKED + r'|\b(?:where|what)\b', task, re.I):
        return set()
    if re.search(r'可以|能|會(?!議)|\bcan\b', task, re.I):
        return {'able'} if re.search('什麼|甚麼|哪些|哪幾|啥|what', task, re.I) and not re.search('去|到|地方|地點|where', task, re.I) else set()
    spots = {'tray': r'車上|托盤|\bon the (?:vehicle|car|tray)', 'table': r'桌|\btable'}
    return mentioned(task)[0] or {k for k, words in spots.items() if re.search(words, task, re.I)}


class Machines:
    """Arm and vehicle where ai-agent knows only a vehicle: 停 must reach both, and a plain go_to must not drive off under the arm"""

    def __init__(self, cell, trouble):
        self._cell, self._trouble = cell, trouble

    def __getattr__(self, name):
        return getattr(self._cell.vehicle, name)

    def drive(self, place):
        try:
            return self._cell.go(place)
        except self._trouble as e:
            return False, str(e)

    def halt(self):
        self._cell.halt()

    def stop(self):
        self._cell.stop()

    def resume(self):
        self._cell.resume()

    def close(self):
        self._cell.close()


class CellSession(VehicleSession):
    """cell: carry.Cell, or anything with vehicle, go(), halt(), stop(), resume(), close(), deliver(), fetch_back(), feels_cargo(),
    see() and zh()"""

    def __init__(self, cell, trouble):
        super().__init__(Machines(cell, trouble))
        self.cell, self.trouble, self.orders = cell, trouble, []      # orders: what was really done, for the report
        # in this command: a thing the arm cannot take, a place that is on no list, and what the order that was done leaves out
        self.unhandled = self.nowhere = None
        self.rest, self.asks = lambda order: '', set()

    def loaded(self):
        try:
            return self.cell.feels_cargo()
        except self.trouble:          # the scale does not answer: nobody knows
            return None

    def list_places(self):
        """Also what is on the vehicle and on the arm's table. Without it the model said 「車上沒有東西」 without having looked"""
        tray, table = self.things()
        return {**super().list_places(), 'the_arm_can_carry': THINGS_TEXT,
                'on_the_arms_table': 'unknown, the camera does not answer' if table is None else list(table.values()) or 'nothing',
                'on_the_vehicle': ('unknown, the scale does not answer' if tray is None else 'nothing' if not tray
                                   else 'something, nobody knows what' if tray == SOMETHING else tray)}

    def things(self):
        """What the scale feels, what the camera over the table sees: ('瓶子' or '', {'cup': '杯子（左邊）'}); None where nobody can tell"""
        loaded, cargo = self.loaded(), self.cell.cargo
        try:
            at = {n: area_of(*p[:2]) for n, p in self.cell.see('table').items()}
            table = {n: self.cell.zh(n) + (f'（{AREAS[a][1][0]}）' if a else '') for n, a in at.items()}
        except self.trouble:
            table = None
        return None if loaded is None else '' if not loaded else self.cell.zh(cargo) if cargo else SOMETHING, table

    def answer(self):
        """To a question about things, in Chinese, from what is there and not from the model"""
        tray, table = self.things()
        on_tray = '車上的重量感測器沒有回應。' if tray is None else f'車上有{tray}。' if tray else '車上沒有東西。'
        on_table = ('手臂桌子上方的相機沒有回應。' if table is None else f"手臂的桌上有{'、'.join(table.values())}。" if table else '手臂的桌上沒有東西。')
        lines = []
        for thing in sorted(self.asks & set(OBJECTS)):
            zh = self.cell.zh(thing)
            if tray == zh:
                lines.append(f'{zh}在車上。')
            elif table and thing in table:
                lines.append(f'{zh}在手臂的桌上{table[thing][len(zh):]}。')
            elif tray in (None, SOMETHING) or table is None:
                lines.append(on_tray + on_table)          # nobody can tell where it is, only this much
            else:
                lines.append(f'手臂的桌上和車上都沒有{zh}。')
        return ''.join(lines) or ''.join(text for k, text in (('tray', on_tray), ('table', on_table)) if k in self.asks)

    def thing(self, given):
        """cup or bottle from any of their names, None for anything else"""
        text = str(given or '').strip().lower()
        return next((n for n, (_, _, zh) in OBJECTS.items() if text == n or any(z in text for z in zh)), None)

    def deliver(self, object, place):  # noqa: A002 (the tool's argument name)
        thing, pid = self.thing(object), self.resolve(place)
        if thing is None:
            return {'error': f"there is no object '{object}'; the arm can handle {THINGS_TEXT}"}
        if pid is None:
            return {'error': f"there is no place '{place}'; the places are {self.names()}. {self.where_text()}"}
        return self._do('deliver', thing, pid, self.name(pid), lambda: self.cell.deliver(thing, pid))

    def unload(self, area):
        aid = area_id(area)
        if aid is None:
            return {'error': f"there is no area '{area}'; the areas are {AREAS_TEXT}"}
        return self._do('unload', None, aid, AREAS[aid][1][0], lambda: self.cell.fetch_back(None, aid))

    def _do(self, what, thing, spot, where, action):
        try:
            result, why = action(), ''
        except self.trouble as e:
            result, why = None, str(e)
        self.orders.append({'what': what, 'thing': thing or result, 'spot': spot, 'where': where, 'done': not why, 'why': why})
        return {'success': not why, **({'error': why} if why else {}), 'vehicle_at': self.at_text()}


def cell_tools(session):
    """No list of allowed values (enum) for object and area: the model often gives the user's own word, and that is right as well"""
    text = {'type': 'string'}
    return [*build_vehicle_tools(session),
            Tool('deliver', 'The robot arm puts ONE object from its table on the vehicle, then the vehicle brings it to ONE place.',
                 {'type': 'object', 'properties': {'object': {**text, 'description': f'what to bring: {THINGS_TEXT}'},
                                                   'place': {**text, 'description': 'the name of the place, as the user said it'}},
                  'required': ['object', 'place']}, lambda object, place: session.deliver(object, place)),  # noqa: A006
            Tool('unload', 'The vehicle comes back to the robot arm, which takes the object off it and puts it in ONE area of its table.',
                 {'type': 'object', 'properties': {'area': {**text, 'description': f'where on the table: {AREAS_TEXT}'}},
                  'required': ['area']}, lambda area: session.unload(area))]


def cell_policy(task, session):
    """ai-agent's rules for driving, and for the two new tools: only what the user named, and only once"""
    vehicle = vehicle_policy(task, session)
    objects, areas = mentioned(task)
    places = tuple(session.places.values())
    begin, driven, requested = len(session.orders), len(session.drives), requested_places(task, places, session.at())
    was, more = session.at(), []          # more: what the model still tried after the order
    session.unhandled, session.nowhere, session.asks = cannot_take(task), None, asks_about(task)

    def wrong_load(pid):
        """Driving there with an empty tray, or with the other thing on it, is not what the user wants"""
        return pid not in (None, ARM) and goes_there(task, session.places[pid], requested) and (
            session.loaded() is False or session.cell.cargo not in (None, *objects))

    def check(name, args):
        if name not in ('deliver', 'unload'):
            pid = session.resolve(args.get('place')) if name == 'go_to' else None
            if name == 'go_to' and len(session.orders) > begin:
                return no_more() if pid not in (None, session.at()) else f'the order is finished; do not drive on. {session.where_text()}'
            if name == 'go_to' and session.unhandled:
                return f"the arm cannot handle '{session.unhandled}', only {THINGS_TEXT}. Do not drive; tell the user"
            if wrong_load(pid):
                return (f'the user wants an object brought to {session.name(pid)}, but it is not on the vehicle, and go_to only drives. '
                        'Call deliver with the object and the place instead')
            return vehicle(name, args)
        if session.backend.halted:
            return 'the user said stop; do nothing more, tell the user where the vehicle stands'
        if len(session.orders) > begin:
            o = session.orders[-1]
            again = name == o['what'] and (name == 'unload' or (session.thing(args.get('object')), session.resolve(args.get('place'))) == (o['thing'], o['spot']))
            return 'this was already done or tried in this command; tell the user what happened' if again else no_more()
        if name == 'unload' and not wants_it_back(task):
            return 'the user did not ask to take anything off the vehicle. Do nothing; answer, or confirm what the user said'
        if name == 'unload':
            return None if area_id(args.get('area')) in areas or not areas else f"the user did not name the area '{args.get('area')}'"
        thing, pid = session.thing(args.get('object')), session.resolve(args.get('place'))
        if thing is None:
            given = str(args.get('object')).strip()
            session.unhandled = session.unhandled or (given if given and given in task else '你說的東西')
            return f"the arm cannot handle '{given}', only {THINGS_TEXT}. Tell the user and do nothing"
        if thing not in objects:
            return f"the user did not ask for '{args.get('object')}'; if the arm cannot handle what the user wants, say so"
        if pid is None and (area_id(args.get('place')) or re.search('桌|table', str(args.get('place')), re.I)):
            return f"'{args.get('place')}' is on the arm's table, not a place to drive to. To put the object there call unload with the area"
        if pid is None:
            given, found = str(args.get('place')).strip(), re.search('[送拿載帶搬運去到往]([^，。；！!？?送拿載帶搬運去到往]{1,8})$', task)
            session.nowhere = given if given and given in task else found.group(1) if found else '那裡'
        if pid is None or already(task, session.places[pid]) or not (
                pid in requested or pid not in avoided_places(task, places) and goes_there(task, session.places[pid], requested)):
            return (f"'{args.get('place')}' is not a place the user named and the vehicle knows; the places are {session.names()}. "
                    'If the place the user wants is not on the list, tell the user and do nothing')
        return None

    def no_more():
        more.append(True)
        return 'one command is one order, and that one is over; tell the user that the rest has to be said again as a new command'

    def rest(order):
        """What the sentence asks for beyond this order. Else the user would believe that all of it was done"""
        others = [] if re.search(TOLD_NOT + '|不是', task, re.I) else [session.cell.zh(t) for t in sorted(objects) if t != order['thing']]
        reached = {order['spot'], *(p for p, _, out in session.drives[driven:] if out.get('success'))}
        before = requested[:requested.index(order['spot'])] if order['spot'] in requested else requested
        left = [] if order['what'] == 'unload' else [
            p for p in requested if p not in reached and not (p == ARM and p in before) and not (p == was and p == requested[0])]
        what = (f"{'、'.join(others)}還沒有處理" if others else f"還沒有去{'、'.join(map(session.name, left))}" if left
                else '後面的還沒有做' if more else '')
        return f'一句話只做一件事，{what}，請再說一次。' if what else ''

    session.rest = rest
    return check


# "the bottle is already at the shelf", said by the model. Only looked for when nothing was carried at all.
CLAIM = r'(?<![沒不未])(?:已經?|都)(?:[^，。！？、]{0,12}?)(?:送[到達去]|放[到在好上回]|拿[回到去]|搬|載[到去]|裝[到上]|卸|取[下回])|(?:送到|拿回來|放好)了'


def report(session, answer, begin=0):
    """What the user reads. When the arm and the vehicle worked together, code writes it from what was really done."""
    lines, where = [], session.name(session.at()) if session.at() else '半路上'
    if len(session.orders) == begin and session.unhandled:
        return f"手臂只能拿{'和'.join(zh[0] for _, _, zh in OBJECTS.values())}，不能拿{session.unhandled}，所以沒有送。車子現在在{where}。"
    if len(session.orders) == begin and session.nowhere:
        return f'清單上沒有{session.nowhere}，所以沒有送。可以去的地方：{session.names()}。車子現在在{where}。'
    if len(session.orders) == begin and re.search(CLAIM, answer or '') and not re.search(r'沒有?|無法|不能|尚未|還未', answer):
        if session.loaded():
            return f"{session.cell.zh(session.cell.cargo) if session.cell.cargo else '東西'}還在車上，車子現在在{where}。"
        return f'這次沒有搬任何東西。車子現在在{where}。'
    if len(session.orders) == begin and session.asks == {'able'}:
        return f'車子可以去{session.names()}。手臂可以把桌上的杯子或瓶子放到車上，請車子送過去，也可以從車上拿回來。一句話做一件事。'
    if len(session.orders) == begin and session.asks:
        return f'{session.answer()}車子現在在{where}。'
    for o in session.orders[begin:]:
        thing = session.cell.zh(o['thing']) if o['thing'] else '東西'
        if o['done']:
            lines.append(f"{thing}已經送到{o['where']}，還在車上，請拿走。" if o['what'] == 'deliver' else f"{thing}已經拿回來，放在{ON_TABLE[o['spot']]}。")
        else:
            lines.append(f"沒有完成：{o['why']}。車子現在在{where}。")
        lines.append(session.rest(o))
    return ''.join(lines) or answer
