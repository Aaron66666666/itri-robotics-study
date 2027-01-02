"""The foreman: takes one order after the other from the book and lets the two machines do it.

How a single order is done (who moves when, what the cameras and the scale must say) is projects/arm_vehicle/scripts/carry.py,
used unchanged. New is what happens around it:
  - an order is done when somebody has taken the thing off the vehicle, not when the vehicle has arrived
  - an order that does not work out is written down with the reason, the thing is brought back to the table, the next one begins
  - but when a machine is out of order, or nobody knows where a thing is, the whole line stops and a person is called. Otherwise
    one broken sensor would make all orders of the day fail within a minute
  - after 停, and after a restart, nothing moves until a person says so
"""
import sys
import threading
import time
import traceback
from collections import deque
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE / 'scripts'), str(HERE.parent / 'arm_vehicle/scripts')]
from arm_numbers import ARM, ON_TABLE  # noqa: E402
from book import ASK, FAILED  # noqa: E402
from carry import Trouble  # noqa: E402
from robot_agent.arm_tools import AREAS, OBJECTS, free_spot  # noqa: E402

PATIENCE = 60.0        # s that the vehicle waits for somebody to take the thing, when there is something else to do
TOO_MANY = 3           # failures in a row: then the reason is probably not in the orders
LATEST = 50            # orders that have ended and are still shown; the book keeps all
LOOK = '手臂停在半路，可能夾著東西。扶好它，按「放開」打開夾爪；拿走東西之後按「看過了」，手臂會回到等待的位置。'


class NotThere(Trouble):
    """It was not there to begin with, so it cannot be lost either"""


class Foreman:
    def __init__(self, book, cell, say=print, patience=PATIENCE, where=None):
        """where: knows whether the vehicle stands where it believes to be (where.Where), None = not checked"""
        self.book, self.cell, self.where, self.patience, self._say = book, cell, where, patience, say
        self.log, self.broken = deque(maxlen=200), None
        self.until, self.missing = None, False         # when the waiting for a person ends, and whether it is for a new thing on the table
        self.failures, self._ended, self._person = 0, threading.Event(), threading.Lock()
        self.stops, self._switch = 0, threading.Lock()
        cell.say = self.say
        look, one_at_a_time = cell.eyes.look, threading.Lock()                 # a question to the desk may need a camera as well

        def look_alone(*args, **more):
            with one_at_a_time:
                return look(*args, **more)
        cell.eyes.look = look_alone
        go = cell.go

        def go_if_it_knows_where_it_is(place):
            lost = self._lost()
            if lost:
                raise Trouble(lost)
            return go(place)
        cell.go = go_if_it_knows_where_it_is
        move, self.tried = cell.move, False            # whether the arm has tried to take the thing

        def move_and_note(*what):
            self.tried = True
            return move(*what)
        cell.move = move_and_note
        if not self._arm_ready(3):           # the program before this one ended in the middle of a move
            cell.halt()
            cell.hand_full = True
        self.worker = None

    def begin(self):
        self.worker = threading.Thread(target=self._work, daemon=True)
        self.worker.start()

    def end(self):
        """The program ends: what moves stops. The order that was being done stays open and is asked about next time"""
        self._ended.set()
        self.cell.halt()
        if self.worker:
            self.worker.join(10.0)

    def say(self, text):
        self.log.append((datetime.now().strftime('%H:%M:%S'), text))
        self._say(text)

    def name(self, o):
        """第 3 張（瓶子 → 貨架）"""
        return f'第 {o.id} 張（{self.what(o)}）'

    def what(self, o):
        if o.what == 'return':
            return f'車上的東西 → {ON_TABLE[o.place]}'
        return f'{self.cell.zh(o.thing) if o.thing else "車子"} → {self.cell.place[o.place]}'

    # ---------- the work ----------
    def _work(self):
        try:
            while not self._ended.is_set():
                seen = self.book.version
                if not self.step():
                    self.book.wait(seen, 0.5)
        except Exception as e:  # noqa: BLE001 - the book cannot be written: nothing may go on that nobody can follow
            self.cell.halt()
            self.broken = str(e)
            self.say(f'[工頭] 停止工作：{e}')

    def step(self):
        """Do the next order; False when there is nothing that may be done"""
        o = None if self.broken or self.cell.hand_full or self.cell.halted else self.book.next()
        if o is None:
            return False
        problem = self.problem()
        if problem:                          # found before anything was done: the order just waits
            self._call_a_person(problem)
            return False
        if self.cell.halted or not self.book.start_next(o):
            return True                      # that took a second or two, and somebody has changed something: look again
        self.say(f'[工頭] 開始做{self.name(o)}')
        try:
            {'deliver': self._deliver, 'return': self._return, 'go': self._go}[o.what](o)
        except Trouble as e:
            self._trouble(o, str(e), isinstance(e, NotThere))
        except Exception as e:  # noqa: BLE001 - a mistake in the program: nobody knows what the machines are doing
            self.cell.halt()
            traceback.print_exc()
            self._ask(o, f'程式發生錯誤（{type(e).__name__}: {e}）')
        self.until, self.missing = None, False
        self.failures = self.failures + 1 if o.state == FAILED else 0
        if self.failures >= TOO_MANY:
            self.failures = 0
            self._call_a_person(f'連續 {TOO_MANY} 張都沒有做成，先停下來。請看一下原因，再按「繼續」')
        return True

    def _deliver(self, o):
        if o.loaded and self._stands_at(o.place):           # the line was stopped here
            if not self.cell.feels_cargo():
                return self._taken(o)                       # who came during the break must not get a second one
            self.cell.cargo = o.thing
            if o.arrived:
                return self._wait_for_a_person(o)
        if not self._has_on_tray(o.thing):
            if o.loaded:                                    # taken off on the way, while the line was stopped
                self.book.gone(o.id)
            self._wait_for_stock(o)
            self._load(o.thing)
        if not o.loaded:
            self.book.loaded(o.id)
        self.cell.drive(o.place)
        self.book.arrived(o.id)
        self._wait_for_a_person(o)

    def _or_once_more(self, do, still_there):
        """When the arm has missed the thing, and it still stands where it was. In Gazebo that was 1 of 220 grasps"""
        self.tried = False
        try:
            return do()
        except Trouble as e:
            if not self.tried or self.cell.halted or self.problem() or not still_there():
                raise
            self.say(f'[工頭] {e}。東西還在原來的地方，再試一次')
        try:
            return do()
        except Trouble as e:
            raise Trouble(f'{e}（試了兩次）') from e

    def _load(self, thing):
        cell = self.cell
        self._or_once_more(lambda: cell.load(thing), lambda: not cell.feels_cargo() and thing in cell.see('table'))

    def _unload(self, area):
        """What is on the tray goes onto the table; returns what it was"""
        cell = self.cell
        return self._or_once_more(lambda: cell.fetch_back(None, area), lambda: cell.feels_cargo() and cell.see('tray'))

    def _return(self, o):
        if not self.cell.feels_cargo():
            raise NotThere('車上沒有東西')
        thing = self._unload(o.place)
        self.book.done(o.id, f'{self.cell.zh(thing)}放回{ON_TABLE[o.place]}')
        self.say(f'[工頭] {self.name(o)}做完了')

    def _go(self, o):
        self._has_on_tray(None)
        self.cell.drive(o.place)
        self.book.arrived(o.id)
        self.book.done(o.id, '到了')
        self.say(f'[工頭] {self.name(o)}到了')

    def _has_on_tray(self, thing):
        """Is this thing on the vehicle already? Anything else an earlier order left there is brought back first"""
        cell = self.cell
        if not cell.feels_cargo():
            return False
        if thing and cell.cargo == thing:
            return True
        cell.come_to_arm()
        if thing and set(cell.see('tray')) == {thing}:
            cell.cargo = thing
            return True
        self._bring_back()
        return False

    def _bring_back(self):
        """What is on the tray goes back to the table, as far as possible from what stands there. Returns (thing, where)"""
        cell = self.cell
        others = [p[:2] for p in cell.see('table').values()]
        room = {a: min((self._distance(free_spot(a, others), p) for p in others), default=0) for a in AREAS if free_spot(a, others)}
        if not room:
            raise Trouble('手臂的桌上沒有空位')
        area = max(room, key=room.get)
        return cell.zh(self._unload(area)), ON_TABLE[area]

    @staticmethod
    def _distance(a, b):
        return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5

    def _wait_for_stock(self, o):
        """The camera looks before the vehicle comes for nothing, and somebody may be about to put a new one there"""
        zh, self.until, self.missing = self.cell.zh(o.thing), time.monotonic() + self.patience, True
        if o.thing not in self.cell.see('table'):
            self.say(f'[工頭] 手臂的桌上沒有{zh}，等人補貨')
            while o.thing not in self.cell.see('table'):
                self.cell.not_halted()
                if time.monotonic() > self.until:
                    raise NotThere(f'手臂的桌上沒有{zh}，等了 {self.patience:.0f} 秒沒有人補')
                time.sleep(2.0)
            time.sleep(2.0)                  # the hands must be away before the arm moves
        self.until, self.missing = None, False

    def _wait_for_a_person(self, o):
        """The vehicle has arrived. Done when the scale feels that the thing is gone"""
        cell, zh = self.cell, self.cell.zh(o.thing)
        self.say(f'[工頭] {zh}到了{cell.place[o.place]}，請拿走')
        self.until, gone = time.monotonic() + self.patience, 0
        while gone < 3:
            cell.not_halted()
            others = self.book.waiting()
            back = next((w for w in others if w.what == 'return'), None)
            if back:
                self.book.fail(o.id, '沒有人拿，叫回來了')
                return self.say(f'[工頭] {self.name(o)}沒有人拿，載回去')
            if others and time.monotonic() > self.until:
                raise Trouble(f'等了 {self.patience:.0f} 秒沒有人拿')
            time.sleep(0.2)
            gone = 0 if cell.feels_cargo() else gone + 1
        self._taken(o)

    def _stands_at(self, place):
        """Near enough for somebody there to take it, also while the vehicle still turns"""
        p, (x, y, _) = self.cell.vehicle.places[place], self.cell.vehicle.pose()
        return self._distance((x, y), (p.x, p.y)) < 0.5

    def _taken(self, o):
        self.cell.cargo = None
        if not o.arrived:
            self.book.arrived(o.id)
        self.book.done(o.id, '有人拿走了')
        self.say(f'[工頭] {self.name(o)}做完了，東西有人拿走了')
        time.sleep(2.0)                      # the hands must be away before the vehicle drives off

    # ---------- when something goes wrong ----------
    def _trouble(self, o, why, was_never_there):
        """Is it this order only, or can the machines not go on either?"""
        if self.cell.halted:
            return self._ask(o, '有人喊停')
        problem = self.problem()
        if problem:
            return self._ask(o, why if problem in why else f'{why}。{problem}')
        try:
            if self.cell.feels_cargo():
                why += '，{}已經放回{}'.format(*self._bring_back())
            elif o.loaded and self._stands_at(o.place):
                return self._taken(o)        # quicker than the vehicle, which still turned, or just when nobody was expected any more
            elif o.thing and not was_never_there and (o.loaded or o.thing not in self.cell.see('table')):
                return self._ask(o, f'{why}。{self.cell.zh(o.thing)}不在車上，也不在桌上，可能掉在地上')
        except Trouble as e:
            return self._ask(o, '有人喊停' if self.cell.halted else f'{why}。東西也放不回桌上：{e}')
        self.book.fail(o.id, why)
        self.say(f'[工頭] {self.name(o)}沒有做成：{why}')

    def _ask(self, o, why):
        self._call_a_person(why, f'{self.name(o)}停下來了：')
        self.book.ask(o.id, why)

    def _call_a_person(self, why, what=''):
        """Nothing moves and no order is begun until somebody says 繼續"""
        self.cell.halt()
        if not self.book.paused:
            self.book.pause(why)
        self.say(f'[需要人] {what}{why}')

    def problem(self):
        """What keeps the machines from working at all, in Chinese, or None. Nothing moves for this"""
        cell = self.cell
        if cell.hand_full:
            return '手臂停在半路，可能夾著東西'
        if not self._arm_ready():
            cell.hand_full = True
            return '手臂沒有回到等待的位置'
        try:
            cell.weight()
            cell.see('table'), cell.see('tray')
        except Trouble as e:
            return str(e)
        if self.where and self.where.silent():
            return '車上的雷射沒有回應'
        if self.where:
            self.where.wait()
        return self._lost()

    def _arm_ready(self, seconds=10):
        end = time.monotonic() + seconds
        while not (self.cell.arm.out_of_the_way() and self.cell.arm.gripper_open()):
            if time.monotonic() > end:
                return False
            time.sleep(0.1)
        return True

    def _lost(self):
        why = self.where and self.where.problem()
        return f'車子不在它以為的地方：{why}。請把它推回充電站，再按「放回充電站了」' if why else None

    # ---------- orders ----------
    def place_names(self):
        return {**self.cell.place, **ON_TABLE}

    def known(self, thing, place):
        """(thing, place id) from any of their names; thing None: only a drive. LookupError says what is not known"""
        names = {n.lower(): t for t, (_, _, zh) in OBJECTS.items() for n in (t, *zh)}
        spots = {n.lower(): p.id for p in self.cell.site.places for n in (p.id, *p.zh, *p.en)}
        if thing and thing.lower() not in names:
            raise LookupError(f'手臂不會拿「{thing}」，只會拿{"和".join(self.cell.zh(t) for t in OBJECTS)}')
        if not place:
            raise LookupError('沒有說地點')
        if place.lower() not in spots:
            raise LookupError(f'清單上沒有「{place}」，可以去的地方：{"、".join(self.cell.place.values())}')
        if thing and spots[place.lower()] == ARM:
            raise LookupError(f'{self.cell.zh(names[thing.lower()])}本來就在手臂那裡')
        return names[thing.lower()] if thing else None, spots[place.lower()]

    def order(self, thing, place, by='', via='', **more):
        """A new order. LookupError, and a line in the book, when it cannot be taken"""
        try:
            thing, place = self.known(thing or '', place or '')
        except LookupError as e:
            self.book.refused(str(e), by, via, thing=thing, place=place)
            self.say(f'[工頭] 不收{by or "有人"}的單（{thing or "車子"} → {place}）：{e}')
            raise
        seen = self.book.version
        o = self.book.order('deliver' if thing else 'go', thing, place, by=by, via=via, **more)
        if self.book.version != seen:
            self.say(f'[工頭] 收到{"急件" if o.urgent else ""}{self.name(o)}' + (f'，{by}下的' if by else ''))
        return o

    def first(self, number, by=''):
        self.say(f'[工頭] {by or "有人"}：{self.name(self.book.first(number, by))}排到最前面')

    # ---------- what people do ----------
    def stop(self, by=''):
        """Everything stands still, now. The order being done waits for a person, the others as well"""
        with self._switch:
            self.stops += 1
            self.cell.halt()                 # first of all, whatever happens to the book
        self.book.pause('有人喊停', by)
        self.say(f'[工頭] {by or "有人"}喊停，全部停下')

    def go_on(self, by=''):
        """Do the order that was asked about again, then the others"""
        stops = self.stops                   # said before this was pressed, not before its turn comes
        with self._person:
            self._wait_until_it_stands()
            if self.broken:
                raise Trouble(self.broken)
            if self.cell.hand_full:
                raise Trouble('手臂上次停在半路，要先按「看過了」')
            lost = self._lost()
            if lost:
                raise Trouble(lost)
            self._last_word(stops)
            for o in self.book.all(ASK):
                self.book.again(o.id, by)
            self.book.resume(by)             # the machines are still halted, and 停 never waits for the disk
            with self._switch:
                if self.stops == stops:
                    self.cell.resume()
            if self.cell.halted:
                self.book.pause('有人喊停')
            self._last_word(stops)
            self.say(f'[工頭] {by or "有人"}說繼續')

    def finished(self, number, by=''):
        """A person has done the rest. The machines still wait for 繼續"""
        self.say(f'[工頭] {by or "有人"}：{self.name(self.book.close_by_hand(number, by))}算完成')

    def cancel(self, number, by=''):
        self.say(f'[工頭] {by or "有人"}：{self.name(self.book.cancel(number, by))}取消')

    def bring_back(self, area, by='', **more):
        """Nobody wants what is on the vehicle. Before all other orders: as long as it is there no other thing can be loaded"""
        o = self.book.order('return', None, area, by=by, urgent=True, **more)
        return self.book.first(o.id, by)

    def alone(self):
        """The watcher has gone: nobody would stop the machines if this program died"""
        self.cell.halt()
        if not self.broken:
            self.broken = '看守程式不見了，機器都停住了。請關掉工頭，再重新打開'
            self.say(f'[需要人] {self.broken}')

    def let_go(self, by=''):
        stops = self.stops                   # said before this was pressed, not before its turn comes
        with self._person:
            self._wait_until_it_stands()
            self._last_word(stops)
            self.cell.let_go()
            self.say(f'[工頭] {by or "有人"}：放開。東西拿走之後按「看過了」')

    def looked_at(self, by=''):
        stops = self.stops                   # said before this was pressed, not before its turn comes
        with self._person:
            self._wait_until_it_stands()
            self._last_word(stops)
            self.cell.looked_at()
            self.say(f'[工頭] {by or "有人"}看過了，手臂回到等待的位置')

    def at_charger(self, by=''):
        """A person has pushed the vehicle back to the charger: now it can know again where it is"""
        with self._person:
            self._wait_until_it_stands()
            self.where.is_at(self.cell.vehicle.places['charger'])
            if self._lost():
                raise Trouble('雷射看到的還是和地圖對不起來。請確認車子停在充電站、方向也對')
            self.say(f'[工頭] {by or "有人"}把車子放回充電站了，位置對了')

    def _last_word(self, stops):
        """停, 繼續, and 停 again while the last step is still ending: the first two are over, the third one counts"""
        if self.stops != stops:
            raise Trouble('剛剛又有人喊停，所以沒有動。要繼續請再按一次')

    def _wait_until_it_stands(self, seconds=15):
        """After 停 the step that was running needs a moment to end"""
        end = time.monotonic() + seconds
        while self.book.running:
            if not self.cell.halted:
                raise Trouble('機器還在做，要先喊停')
            if time.monotonic() > end:
                raise Trouble('還在停下來，請等一下再按')
            time.sleep(0.05)

    # ---------- for the page and for questions ----------
    def doing(self):
        """What is going on right now, in one line"""
        cell, o = self.cell, self.book.running
        if self.broken:
            return self.broken
        if cell.halted or self.book.paused:
            return '停住了'
        if o is None:
            return '沒有單，等著'
        if cell.arm.arm.process is not None:
            return f'手臂正在搬{cell.zh(o.thing) if o.thing else "東西"}'
        if cell.vehicle.moving_to:
            return f'車子正在開往{cell.place[cell.vehicle.moving_to]}'
        if self.until:
            left = max(0, round(self.until - time.monotonic()))
            if self.missing:
                return f'手臂的桌上沒有{cell.zh(o.thing)}，等人補貨（還等 {left} 秒）'
            return f'{cell.zh(o.thing)}在{cell.place[o.place]}等人拿走' + (f'（還等 {left} 秒）' if self.book.waiting() else '')
        return '準備中'

    def needs(self):
        """[what only a person can do], the most urgent first"""
        cell, out, lost = self.cell, [], None if self.cell.vehicle.moving_to else self._lost()
        if cell.hand_full:
            out.append({'kind': 'arm', 'text': LOOK})
        if lost:
            out.append({'kind': 'lost', 'text': lost})
        for o in self.book.all(ASK):
            out.append({'kind': 'order', 'id': o.id, 'text': f'{self.name(o)}做到一半停了：{o.why}'})
        if not out and self.book.paused:
            out.append({'kind': 'paused', 'text': self.book.paused})
        return out

    def state(self):
        cell, v, now = self.cell, self.cell.vehicle, self.book.running
        try:
            x, y, yaw = v.pose()
            tray = (cell.zh(cell.cargo) if cell.cargo else '東西') if cell.feels_cargo() else ''
        except (Trouble, RuntimeError):
            x, y, yaw, tray = None, None, None, None
        return {'version': self.book.version, 'doing': self.doing(), 'needs': self.needs(), 'paused': self.book.paused, 'broken': self.broken,
                'vehicle': {'x': x, 'y': y, 'yaw': yaw, 'moving_to': v.moving_to}, 'tray': tray,
                'arm': 'stopped' if cell.hand_full else 'moving' if cell.arm.arm.process is not None else 'ready',
                'orders': [{**o, 'text': self.what(self.book[o['id']])} for o in self.book.rows(LATEST)], 'waiting': [o.id for o in self.book.waiting()],
                'running': now and now.id, 'log': list(self.log)}
