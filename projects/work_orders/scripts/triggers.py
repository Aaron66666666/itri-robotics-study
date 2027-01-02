"""Orders that nobody has to give: at fixed times, and when a place runs out of something. The rules are data, rules.json:

  {"at":     [{"time": "09:00", "days": "一二三四五", "thing": "cup", "place": "packing"}],       without days: every day; thing null: only drive
   "refill": [{"place": "shelf", "thing": "cup", "below": 1}]}                                  when fewer than this are left

How many are left is told by a sensor, another program or the button on the page (POST /stock). For one thing and place there is
never more than one such order that is not finished.
"""
import re
import threading
from datetime import datetime, timedelta
from itertools import product
from pathlib import Path

from book import FAILED, OPEN

HERE = Path(__file__).resolve().parents[1]
LATE = timedelta(minutes=15)             # the program was not running at the time: after this it is not made up for
AFTER_A_FAILURE = timedelta(minutes=5)   # else a place nobody can reach would be tried again every second
DAYS = '一二三四五六日'


class Triggers:
    def __init__(self, foreman, rules, now=datetime.now):
        self.foreman, self.now, self.given, self.trouble, self._one = foreman, now, set(), '', threading.Lock()
        for key in set(rules) - {'at', 'refill'}:
            raise ValueError(f'自動下單的規則裡不認得「{key}」')
        self.at = [self._time(r) for r in rules.get('at', [])]
        self.refill = {self._names(r): self._below(r) for r in rules.get('refill', [])}

    def _names(self, r):
        try:
            return self.foreman.known(r.get('thing') or '', r.get('place') or '')
        except LookupError as e:
            raise ValueError(f'自動下單的規則不對：{e}') from e

    def _time(self, r):
        time, days = str(r.get('time')), r.get('days', DAYS)
        if not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', time):
            raise ValueError(f'自動下單的規則不對：時間「{time}」要寫成 09:00')
        if not days or set(days) - set(DAYS):
            raise ValueError(f'自動下單的規則不對：「{days}」要用「{DAYS}」來寫')
        return time, days, *self._names(r)

    @staticmethod
    def _below(r):
        if not isinstance(r.get('below'), int) or r['below'] < 1:
            raise ValueError('自動下單的規則不對：below 要是 1 以上的整數')
        return r['below']

    def begin(self):
        threading.Thread(target=self._work, daemon=True).start()
        return self

    def _work(self):
        pause = threading.Event()
        while True:
            self.look()
            pause.wait(1.0)

    def look(self):
        """Once a second: is it time for something? The number of the order is the rule and the day, and the book takes a number only
        once, so it does not matter how often this looks or how often the program is started"""
        now = self.now()
        for day, (time, days, thing, place) in product((now - timedelta(days=1), now), self.at):          # 23:55 is late at 00:05 as well
            due = day.replace(hour=int(time[:2]), minute=int(time[3:]), second=0, microsecond=0)
            ref = f'{due:%Y-%m-%d} {time} {thing or "-"} {place}'
            if due <= now < due + LATE and DAYS[due.weekday()] in days and ref not in self.given:
                try:
                    self.foreman.order(thing, place, by='時間表', via='schedule', ref=ref)
                    self.given.add(ref)
                except Exception as e:  # noqa: BLE001 - the next ones must still be given, and this one is tried again
                    if str(e) != self.trouble:
                        self.foreman.say(f'[時間表] {time} 的單下不了，會再試：{e}')
                    self.trouble = str(e)

    def stock(self, thing, place, left, by=''):
        """So many are left there. Returns the order that refills it, or None when none is needed (yet)"""
        pair = self.foreman.known(thing, place)
        if pair not in self.refill:
            raise LookupError(f'沒有「{thing}在{place}」的補貨規則')
        if left >= self.refill[pair]:
            return None
        with self._one:                      # told by two at the same moment: the second one finds the order of the first
            return self._refill(pair, by)

    def _refill(self, pair, by):
        mine = [o for o in self.foreman.book.all() if (o.thing, o.place) == pair]
        for o in mine:
            if o.state in OPEN:
                return o
        last = max((o for o in mine if o.ended), key=lambda o: o.ended, default=None)
        if last and last.state == FAILED and self.now() - datetime.fromisoformat(last.ended).replace(tzinfo=None) < AFTER_A_FAILURE:
            return None
        return self.foreman.order(*pair, by='補貨', via=f'stock{" " + by if by else ""}')

    def rows(self):
        """For the page"""
        return {'at': [{'time': t, 'days': '' if d == DAYS else d, 'thing': thing, 'place': place} for t, d, thing, place in self.at],
                'refill': [{'thing': t, 'place': p, 'below': n} for (t, p), n in self.refill.items()]}
