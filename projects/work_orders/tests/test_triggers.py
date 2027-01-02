"""Orders that nobody has to give: at fixed times, and when a place runs out of something"""
from datetime import datetime, timedelta
import json
import threading
import time

import pytest

from book import DONE, FAILED, WAITING
import triggers as triggers_module
from triggers import Triggers

RULES = {'at': [{'time': '09:00', 'days': '一二三四五', 'thing': 'cup', 'place': 'packing'}, {'time': '17:30', 'thing': None, 'place': 'charger'}],
         'refill': [{'place': 'shelf', 'thing': 'cup', 'below': 1}, {'place': 'door', 'thing': 'bottle', 'below': 2}]}
MONDAY = datetime(2027, 1, 4, 8, 59, 58)


@pytest.fixture
def auto(shop):
    now = [MONDAY]
    t = Triggers(shop.foreman, RULES, now=lambda: now[0])
    t.now_is = lambda when: now.__setitem__(0, when)
    return t


def orders(shop):
    return [(o.thing, o.place, o.by) for o in shop.book.orders.values()]


def test_once_a_day_at_its_time(auto, shop):
    auto.look()
    assert not shop.book.orders
    for seconds in range(0, 3600, 7):                           # looked at again and again
        auto.now_is(MONDAY + timedelta(seconds=seconds))
        auto.look()
    assert orders(shop) == [('cup', 'packing', '時間表')]
    auto.now_is(MONDAY.replace(hour=17, minute=31))
    auto.look()
    assert orders(shop)[1:] == [(None, 'charger', '時間表')]
    auto.now_is(MONDAY + timedelta(days=1, seconds=5))
    auto.look()
    assert orders(shop)[2:] == [('cup', 'packing', '時間表')]


def test_what_could_not_be_written_down_is_tried_again(auto, shop, monkeypatch):
    """The disk was full for a moment: the order must not get lost, and the next ones must still be given"""
    order, tried = shop.foreman.order, []

    def full(*names, **more):
        tried.append(names)
        if len(tried) == 1:
            raise RuntimeError('單子簿寫不進去')
        return order(*names, **more)
    monkeypatch.setattr(shop.foreman, 'order', full)
    auto.now_is(MONDAY + timedelta(seconds=10))
    for _ in range(3):
        auto.look()
    assert orders(shop) == [('cup', 'packing', '時間表')] and len(tried) == 2


def test_told_by_two_at_the_same_moment(auto, shop, monkeypatch):
    order, got = shop.foreman.order, []

    def slowly(*names, **more):
        time.sleep(0.05)
        return order(*names, **more)
    monkeypatch.setattr(shop.foreman, 'order', slowly)
    both = [threading.Thread(target=lambda by=by: got.append(auto.stock('cup', 'shelf', 0, by=by).id)) for by in ('感測器', '林')]
    [t.start() for t in both], [t.join() for t in both]
    assert got == [1, 1] and len(shop.book.orders) == 1


def test_just_before_midnight(shop):
    night, now = {'at': [{'time': '23:55', 'days': '一', 'thing': 'cup', 'place': 'door'}]}, MONDAY.replace(hour=0, minute=5) + timedelta(days=1)
    for _ in range(2):                                          # opened at 00:05 on Tuesday, and once more
        Triggers(shop.foreman, night, now=lambda: now).look()
    assert orders(shop) == [('cup', 'door', '時間表')]


def test_only_on_its_days(auto, shop):
    auto.now_is(datetime(2027, 1, 2, 9, 0, 5))                  # a Saturday
    auto.look()
    assert not shop.book.orders


def test_not_twice_after_a_restart(auto, shop):
    auto.now_is(MONDAY + timedelta(seconds=10))
    auto.look()
    shop.book.close()
    shop.open()
    again = Triggers(shop.foreman, RULES, now=lambda: MONDAY + timedelta(seconds=40))
    again.look()
    assert orders(shop) == [('cup', 'packing', '時間表')]


def test_a_program_started_late_catches_up_only_a_little(shop):
    for minutes, n in ((14, 1), (20, 1)):
        Triggers(shop.foreman, RULES, now=lambda: MONDAY + timedelta(minutes=minutes)).look()
        assert len(shop.book.orders) == n
    shop.book.close()


def test_started_long_after_its_time(shop):
    Triggers(shop.foreman, RULES, now=lambda: MONDAY + timedelta(hours=3)).look()
    assert not shop.book.orders


def test_empty_means_refill_but_only_once(auto, shop):
    first = auto.stock('cup', 'shelf', 0, by='感測器')
    assert orders(shop) == [('cup', 'shelf', '補貨')]
    assert [auto.stock('cup', 'shelf', 0).id for _ in range(5)] == [first.id] * 5       # a sensor says it again every second
    shop.work()
    assert shop.states() == [DONE]
    assert auto.stock('cup', 'shelf', 1) is None
    auto.stock('cup', 'shelf', 0)
    assert shop.states() == [DONE, WAITING]


def test_below_two(auto, shop):
    assert auto.stock('瓶子', '門口', 2) is None and auto.stock('瓶子', '門口', 1) is not None


def test_after_a_failure_it_waits_before_it_tries_again(auto, shop):
    shop.nobody_at = {'shelf'}
    auto.stock('cup', 'shelf', 0)
    shop.order(('bottle', 'door'))
    shop.work()
    assert shop.states() == [FAILED, DONE]
    now = datetime.now()
    auto.now_is(now + timedelta(seconds=30))
    assert auto.stock('cup', 'shelf', 0) is None
    auto.now_is(now + timedelta(minutes=6))
    assert auto.stock('cup', 'shelf', 0) is not None


def test_without_a_rule(auto):
    with pytest.raises(LookupError, match='規則'):
        auto.stock('bottle', 'shelf', 0)


@pytest.mark.parametrize('rules, word', [
    ({'at': [{'time': '25:00', 'thing': 'cup', 'place': 'door'}]}, '25:00'), ({'at': [{'time': '09:00', 'thing': 'cup', 'place': '會議室'}]}, '會議室'),
    ({'refill': [{'place': 'shelf', 'thing': '椅子', 'below': 1}]}, '椅子'), ({'at': [{'time': '09:00', 'days': '一八', 'thing': 'cup', 'place': 'door'}]}, '八'),
    ({'refill': [{'place': 'shelf', 'thing': 'cup', 'below': 0}]}, 'below'), ({'atx': []}, 'atx')])
def test_a_wrong_rule_is_found_when_the_program_starts(shop, rules, word):
    with pytest.raises(ValueError, match=word):
        Triggers(shop.foreman, rules)


def test_the_rules_of_this_folder_are_good(shop):
    for name in ('rules.json', 'rules_example.json'):
        Triggers(shop.foreman, json.loads((triggers_module.HERE / name).read_text()))
