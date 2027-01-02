"""The order book: pure Python, no ROS, no simulation, no model."""
import csv
import io
import json
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from book import ASK, Book, CANCELLED, DONE, FAILED, RUNNING, WAITING  # noqa: E402


@pytest.fixture
def book(tmp_path):
    with Book(tmp_path) as b:
        yield b


def give(book, *orders, **more):
    return [book.order('deliver', thing, place, by='林', via='test', **more).id for thing, place in orders]


def done(book):
    o = book.start(book.next().id)
    return book.done(o.id, '拿走了').id


def test_first_come_first_served(book):
    assert give(book, ('bottle', 'shelf'), ('cup', 'door'), ('cup', 'shelf')) == [1, 2, 3]
    assert [done(book), done(book), done(book)] == [1, 2, 3] and book.next() is None


def test_urgent_orders_go_first_but_interrupt_nothing(book):
    give(book, ('bottle', 'shelf'), ('cup', 'door'))
    book.start(1)
    give(book, ('cup', 'shelf'), ('bottle', 'door'), urgent=True)
    assert book.next() is None                      # one at a time
    book.done(1)
    assert [done(book), done(book), done(book)] == [3, 4, 2]


def test_what_a_person_puts_first_goes_before_everything(book):
    give(book, ('bottle', 'shelf'), ('cup', 'door'), ('cup', 'packing'))
    give(book, ('cup', 'shelf'), urgent=True)
    book.first(2, by='林')
    book.first(3, by='林')                           # the last word counts
    assert [o.id for o in book.waiting()] == [3, 2, 4, 1]


def test_nothing_is_done_while_it_is_paused(book):
    give(book, ('bottle', 'shelf'))
    book.pause('有人喊停', by='林')
    assert book.next() is None and book.paused == '有人喊停'
    book.resume(by='林')
    assert book.next().id == 1


def test_a_person_has_to_answer_before_it_goes_on(book):
    give(book, ('bottle', 'shelf'), ('cup', 'door'))
    book.start(1)
    book.ask(1, '有人喊停')
    assert book.next() is None
    with pytest.raises(ValueError, match='第 1 張'):
        book.resume(by='林')
    book.again(1, by='林')
    assert book.next().id == 1                       # the same one, before the others
    book.start(1)
    book.ask(1, '有人喊停')
    book.close_by_hand(1, by='林')
    assert book[1].state == DONE and '林' in book[1].why and book.next().id == 2


def test_cancel(book):
    give(book, ('bottle', 'shelf'), ('cup', 'door'), ('cup', 'shelf'))
    book.cancel(2, by='林')
    assert book[2].state == CANCELLED
    book.start(1)
    with pytest.raises(ValueError, match='正在做'):
        book.cancel(1, by='林')
    book.ask(1, '有人喊停')
    book.cancel(1, by='林')
    assert book[1].state == CANCELLED and book.next().id == 3
    with pytest.raises(ValueError, match='沒有第 9 張'):
        book.cancel(9, by='林')
    with pytest.raises(ValueError, match='已經取消'):
        book.cancel(2, by='林')


def test_the_same_order_from_another_system_is_taken_once(book):
    a = book.order('deliver', 'cup', 'door', by='WMS', ref='PO-7')
    assert book.order('deliver', 'cup', 'door', by='WMS', ref='PO-7').id == a.id and len(book.orders) == 1
    assert book.order('deliver', 'cup', 'door', by='WMS').id != a.id


def test_everything_is_there_after_a_restart(tmp_path):
    with Book(tmp_path) as b:
        give(b, ('bottle', 'shelf'), ('cup', 'door'), ('cup', 'shelf'), ('bottle', 'door'), ('bottle', 'packing'))
        done(b)
        b.start(2)
        b.fail(2, '路被擋住')
        b.cancel(3, by='林')
        b.first(5, by='林')
        before = {i: vars(o) for i, o in b.orders.items()}
    with Book(tmp_path) as b:
        assert {i: vars(o) for i, o in b.orders.items()} == before and not b.paused
        assert [b[i].state for i in (1, 2, 3, 4, 5)] == [DONE, FAILED, CANCELLED, WAITING, WAITING] and b.next().id == 5
        assert b.order('deliver', 'cup', 'door').id == 6          # numbers are never used twice


def test_an_order_that_was_being_done_is_never_simply_done_again(tmp_path):
    with Book(tmp_path) as b:
        give(b, ('bottle', 'shelf'), ('cup', 'door'))
        b.start(1)
    with Book(tmp_path) as b:
        assert b[1].state == ASK and b.paused and b.next() is None and b[2].state == WAITING
        b.close_by_hand(1, by='林')
        b.resume(by='林')
        assert b.next().id == 2


def test_the_power_may_fail_at_any_moment(tmp_path):
    """Cut the file after every single byte: it always opens, and no order whose line was finished is lost"""
    whole = tmp_path / 'whole'
    with Book(whole) as b:
        give(b, ('bottle', 'shelf'), ('cup', 'door'))
        done(b)
        b.start(2)
        b.arrived(2)
    data = (whole / 'orders.jsonl').read_bytes()
    for n in range(len(data) + 1):
        cut = tmp_path / 'cut'
        cut.mkdir(exist_ok=True)
        (cut / 'orders.jsonl').write_bytes(data[:n])
        lines = [json.loads(line) for line in data[:n].split(b'\n')[:-1]]
        with Book(cut) as b:
            assert sorted(b.orders) == [e['id'] for e in lines if e['event'] == 'ordered']
            assert not any(o.state == RUNNING for o in b.orders.values())
            b.order('go', None, 'charger')            # and it can be written to
        with Book(cut) as b:
            assert b.orders[max(b.orders)].what == 'go'


def test_a_damaged_book_is_not_guessed_at(tmp_path):
    with Book(tmp_path) as b:
        give(b, ('bottle', 'shelf'), ('cup', 'door'), ('cup', 'shelf'))
    f = tmp_path / 'orders.jsonl'
    lines = f.read_bytes().split(b'\n')
    lines[2] = b'#' * 20
    f.write_bytes(b'\n'.join(lines))
    with pytest.raises(RuntimeError, match='第 3 行'):
        Book(tmp_path)
    assert f.read_bytes() == b'\n'.join(lines)        # left as it was


def test_only_one_foreman_at_a_time(book, tmp_path):
    with pytest.raises(RuntimeError, match='另一個'):
        Book(tmp_path)


def test_many_at_the_same_time(book):
    def many():
        for _ in range(30):
            book.order('deliver', 'cup', 'door')
    threads = [threading.Thread(target=many) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(book.orders) == list(range(1, 241))
    assert [e['id'] for e in map(json.loads, book.file.read_text().splitlines()) if e['event'] == 'ordered'] == list(range(1, 241))


def test_the_last_ones_only(book):
    """The page asks for them every second, and the book of a year has thousands"""
    for _ in range(8):
        book.order('deliver', 'cup', 'door')
    for n in (1, 2, 4, 5, 6):
        book.start(n), book.done(n, '有人拿走了')
    book.cancel(7)
    assert [o['id'] for o in book.rows(3)] == [3, 5, 6, 7, 8] and len(book.rows()) == 8


def test_only_numbers_of_other_systems_in_the_table(book):
    for via, ref in (('page', 'page 1 0.5'), ('schedule', '2027-01-04 09:00 cup door'), ('WMS', 'PO-7')):
        book.order('deliver', 'cup', 'door', via=via, ref=ref)
    assert [line.split(',')[-1].strip() for line in book.csv({}, {}).splitlines()[1:]] == ['', '', 'PO-7']


def test_the_table_for_excel(book):
    book.order('deliver', 'cup', 'door', by='=1+1', said='急件, "快"\n點')
    book.start(1)
    book.fail(1, '路被擋住')
    text = book.csv({'cup': '杯子'}, {'door': '門口'})
    assert text.startswith('\ufeff')                   # Excel reads the Chinese only with this mark
    head, row = list(csv.reader(io.StringIO(text[1:])))
    got = dict(zip(head, row))
    assert got['編號'] == '1' and got['東西'] == '杯子' and got['地點'] == '門口' and got['結果'] == '失敗' and got['原因'] == '路被擋住'
    assert got['誰下的'] == "'=1+1"                    # never a formula
    assert got['開始'] and got['結束'] and got['原話'] == '急件, "快"\n點'


def test_a_number_of_another_system_means_one_thing_only(book):
    book.order('deliver', 'cup', 'door', by='WMS', ref='PO-7')
    with pytest.raises(ValueError, match='PO-7'):
        book.order('deliver', 'bottle', 'door', by='WMS', ref='PO-7')
    assert book.order('deliver', 'bottle', 'door', by='MES', ref='PO-7').id == 2        # another system counts for itself


def test_nobody_is_told_that_it_worked_when_the_disk_is_full(book, monkeypatch):
    import os
    give(book, ('cup', 'door'))
    before, write, real = book.file.read_bytes(), [], os.write

    def half(fd, data):
        if write:
            raise OSError(28, 'No space left on device')
        write.append(1)
        return real(fd, bytes(data[:10]))
    monkeypatch.setattr(os, 'write', half)
    with pytest.raises(RuntimeError, match='寫不進去'):
        book.order('deliver', 'bottle', 'door')
    monkeypatch.undo()
    assert book.file.read_bytes() == before and list(book.orders) == [1]
    assert book.order('deliver', 'bottle', 'door').id == 2


def test_orders_that_make_no_sense_are_not_written_down(book):
    for what, thing, place in (('deliver', None, 'door'), ('deliver', 'cup', None), ('go', None, None), ('dance', 'cup', 'door')):
        with pytest.raises(ValueError):
            book.order(what, thing, place)
    give(book, ('cup', 'door'), ('bottle', 'door'))
    book.start(1)
    with pytest.raises(ValueError):
        book.start(2)                                 # one at a time
    with pytest.raises(ValueError):
        book.done(2)
    assert book.file.read_text().count('\n') == 3


def test_whoever_waits_is_told_about_changes(book):
    seen = book.version
    threading.Timer(0.05, lambda: book.order('deliver', 'cup', 'door')).start()
    assert book.wait(seen, 5) == seen + 1 and book.wait(seen + 1, 0.01) == seen + 1
