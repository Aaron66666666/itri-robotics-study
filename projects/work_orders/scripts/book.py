"""The order book: every order that was ever given, and what became of it.

It works like an account book: one event per line in orders.jsonl, only ever added at the end, and on the disk before anybody is
told that it worked. How the orders stand now is worked out from these lines, so a program that crashes loses nothing:
  - a last line that is cut off was never confirmed to anybody: it is taken out
  - any other line that cannot be read means that the file was damaged: the book stays closed until a person has looked
  - an order that was being done when the program ended is not done again by itself: a person has to say what happened to it
"""
import csv
import fcntl
import io
import json
import os
import threading
from dataclasses import asdict, dataclass
from datetime import datetime
from heapq import nlargest
from pathlib import Path

WAITING, RUNNING, ASK, DONE, FAILED, CANCELLED = 'waiting', 'running', 'ask', 'done', 'failed', 'cancelled'
OPEN = (WAITING, RUNNING, ASK)
IN_CHINESE = {WAITING: '等待', RUNNING: '進行中', ASK: '等人確認', DONE: '完成', FAILED: '失敗', CANCELLED: '取消'}
OWN = ('page', 'schedule')                     # their orders have a number too, but it means nothing to a person
KINDS = {'deliver': '送貨', 'return': '帶回桌上', 'go': '開車'}


@dataclass
class Order:
    id: int
    what: str                   # deliver a thing to a place | return what is on the vehicle to an area of the table | go to a place
    thing: str | None
    place: str
    by: str                     # who gave it
    via: str                    # and how: chat, page, schedule, stock or the name of another system
    urgent: bool
    said: str | None            # the sentence it came from
    ref: str | None             # the number it has in another system
    ordered: str
    state: str = WAITING
    why: str = ''
    started: str | None = None
    loaded: str | None = None
    arrived: str | None = None
    ended: str | None = None
    front: int = 0              # put first by a person; the last one put first has the highest number


class Book:
    def __init__(self, folder):
        self.file = Path(folder) / 'orders.jsonl'
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.orders, self.version, self._paused = {}, 0, None
        self._changed = threading.Condition(threading.RLock())
        self._fd = os.open(self.file, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o644)
        try:
            try:
                fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)        # let go by the system when the program dies
            except OSError:
                raise RuntimeError('另一個工頭正在用這本單子簿') from None
            self._read()
            for o in list(self.orders.values()):
                if o.state == RUNNING:
                    self.ask(o.id, '程式中斷過，不知道做到哪裡')
        except BaseException:
            self.close()
            raise

    def close(self):
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def __getitem__(self, number) -> Order:
        if number not in self.orders:
            raise ValueError(f'沒有第 {number} 張單')
        return self.orders[number]

    # ---------- the file ----------
    def _read(self):
        data = self.file.read_bytes()
        whole = data[:data.rfind(b'\n') + 1]
        for n, line in enumerate(whole.split(b'\n')[:-1], 1):
            try:
                self._apply(json.loads(line))
            except (ValueError, KeyError, TypeError) as e:
                raise RuntimeError(f'單子簿的第 {n} 行壞了，要有人先看過：{self.file}') from e
        if len(whole) < len(data):
            os.ftruncate(self._fd, len(whole))
            os.fsync(self._fd)

    def _write(self, event, **data):
        """First onto the disk, then into the memory"""
        line = json.dumps({'event': event, 'at': datetime.now().astimezone().isoformat(timespec='seconds'), **data},
                          ensure_ascii=False).encode('utf-8', 'replace') + b'\n'
        size, rest = os.fstat(self._fd).st_size, memoryview(line)
        try:
            while rest:
                rest = rest[os.write(self._fd, rest):]
            os.fsync(self._fd)
        except OSError as e:
            os.ftruncate(self._fd, size)              # no half line in the middle of the book
            raise RuntimeError(f'單子簿寫不進去：{e.strerror}') from e
        self._apply(json.loads(line))
        self._changed.notify_all()

    def _apply(self, e):
        """The only place where an order changes, both while working and when the file is read again"""
        event, at = e['event'], e['at']
        if event == 'ordered':
            self.orders[e['id']] = Order(**{k: v for k, v in e.items() if k not in ('event', 'at')}, ordered=at)
        elif event == 'paused':
            self._paused = e['why']
        elif event == 'resumed':
            self._paused = None
        elif event == 'refused':
            pass                     # never became an order; only so that one can look up who wanted what
        else:
            o = self[e['id']]
            o.why = e.get('why', '')
            if event == 'started':
                o.state, o.started = RUNNING, o.started or at
            elif event in ('loaded', 'gone'):
                o.loaded = at if event == 'loaded' else None
            elif event == 'arrived':
                o.arrived, o.loaded = at, o.loaded or at          # books from before there was a 'loaded'
            elif event in ('first', 'again'):
                o.state, o.front = WAITING, 1 + max(x.front for x in self.orders.values())
            elif event in (ASK, DONE, FAILED, CANCELLED):
                o.state, o.ended = event, None if event == ASK else at
            else:
                raise ValueError(event)
        self.version += 1

    def _change(self, event, number, allowed, **data):
        with self._changed:
            o = self[number]
            if o.state not in allowed:
                raise ValueError(f'第 {number} 張' + ('正在做' if o.state == RUNNING else '還沒開始做' if o.state == WAITING else
                                                    '在等人確認' if o.state == ASK else f'已經{IN_CHINESE[o.state]}了'))
            self._write(event, id=number, **data)
            return o

    # ---------- what people and other systems may do ----------
    def order(self, what, thing, place, by='', via='', urgent=False, said=None, ref=None) -> Order:
        if what not in KINDS or not place or (what == 'deliver') != bool(thing):
            raise ValueError(f'這張單不完整：{what} {thing} {place}')
        with self._changed:
            for o in self.orders.values() if ref else ():
                if (o.by, o.ref) == (by, ref):        # asked again because the answer got lost on the way
                    if (o.what, o.thing, o.place) != (what, thing, place):
                        raise ValueError(f'單號 {ref} 已經用在第 {o.id} 張，內容不一樣')
                    return o
            number = 1 + max(self.orders, default=0)
            self._write('ordered', id=number, what=what, thing=thing, place=place, by=by, via=via, urgent=bool(urgent), said=said, ref=ref)
            return self[number]

    def cancel(self, number, by=''):
        return self._change(CANCELLED, number, (WAITING, ASK), why=f'{by or "有人"}取消', by=by)

    def first(self, number, by=''):
        return self._change('first', number, (WAITING,), by=by)

    def again(self, number, by=''):
        """A person has looked: do it again, before all others"""
        return self._change('again', number, (ASK,), by=by)

    def close_by_hand(self, number, by=''):
        return self._change(DONE, number, (ASK,), why=f'{by or "有人"}確認完成', by=by)

    def refused(self, why, by='', via='', **what):
        with self._changed:
            self._write('refused', why=why, by=by, via=via, what=what)

    def pause(self, why, by=''):
        with self._changed:
            self._write('paused', why=why, by=by)

    def resume(self, by=''):
        with self._changed:
            for o in self.orders.values():
                if o.state == ASK:
                    raise ValueError(f'第 {o.id} 張還在等人確認')
            if self._paused:
                self._write('resumed', by=by)

    # ---------- what the foreman does ----------
    def start_next(self, o):
        """Begin with this one if it is still the next. False: cancelled meanwhile, or another one is more urgent"""
        with self._changed:
            return self.next() is o and bool(self.start(o.id))

    def start(self, number):
        with self._changed:
            if any(o.state == RUNNING for o in self.orders.values()):
                raise ValueError('一次只做一張單')
            return self._change('started', number, (WAITING,))

    def loaded(self, number):
        return self._change('loaded', number, (RUNNING,))

    def gone(self, number):
        """What was loaded for this order is not on the vehicle any more; another one will be"""
        return self._change('gone', number, (RUNNING,))

    def arrived(self, number):
        return self._change('arrived', number, (RUNNING,))

    def done(self, number, why=''):
        return self._change(DONE, number, (RUNNING,), why=why)

    def fail(self, number, why):
        return self._change(FAILED, number, (RUNNING,), why=why)

    def ask(self, number, why):
        return self._change(ASK, number, (RUNNING,), why=why)

    # ---------- how it stands ----------
    def all(self, *states):
        """Those in one of these states, or all. A list of its own: others may write into the book while it is read"""
        with self._changed:
            return [o for o in self.orders.values() if not states or o.state in states]

    @property
    def paused(self):
        """Why no order is begun, or None"""
        with self._changed:
            return self._paused or next((f'第 {o.id} 張要有人確認' for o in self.orders.values() if o.state == ASK), None)

    @property
    def running(self):
        with self._changed:
            return next((o for o in self.orders.values() if o.state == RUNNING), None)

    def waiting(self):
        """In the order in which they will be done: put first by a person, urgent, first come first served"""
        with self._changed:
            return sorted((o for o in self.orders.values() if o.state == WAITING), key=lambda o: (-o.front, not o.urgent, o.id))

    def next(self):
        with self._changed:
            return None if self.paused or self.running else next(iter(self.waiting()), None)

    def wait(self, version, seconds):
        """Until the book is newer than this version, or the time is over; the version it has then"""
        with self._changed:
            self._changed.wait_for(lambda: self.version != version, seconds)
            return self.version

    def rows(self, last=None):
        """All of them, or with last those that are still open and the last ones that have ended"""
        with self._changed:
            orders = self.orders.values()
            if last is not None:
                ended = {o.id for o in nlargest(last, (o for o in orders if o.ended), key=lambda o: (o.ended, o.id))}
                orders = [o for o in orders if not o.ended or o.id in ended]
            return [asdict(o) for o in orders]

    def csv(self, things, places):
        """The table for a spreadsheet program"""
        def safe(text):           # a name that begins like a formula must stay a name
            return "'" + text if text[:1] in ('=', '+', '-', '@', '\t', '\r') else text

        def when(at):
            return at[:19].replace('T', ' ') if at else ''
        out = io.StringIO()
        table = csv.writer(out)
        table.writerow(['編號', '工作', '東西', '地點', '急件', '誰下的', '從哪裡下的', '下單', '開始', '送到', '結束', '結果', '原因', '原話', '外部單號'])
        for o in self.rows():
            table.writerow([o['id'], KINDS[o['what']], things.get(o['thing'], o['thing'] or ''), places.get(o['place'], o['place']),
                            '急' if o['urgent'] else '', safe(o['by']), safe(o['via']), when(o['ordered']), when(o['started']), when(o['arrived']),
                            when(o['ended']), IN_CHINESE[o['state']], safe(o['why']), safe(o['said'] or ''), safe(o['ref'] or '') if o['via'] not in OWN else ''])
        return '\ufeff' + out.getvalue()
