"""The foreman: what he does with the orders, and when he has to call a person"""
import threading
import time

import pytest

from book import ASK, CANCELLED, DONE, FAILED, WAITING
from carry import Trouble
import foreman as foreman_module
from robot_agent.arm_tools import AREAS
from robot_agent.vehicle_tools import BLOCKED_ON_THE_WAY


def test_one_after_the_other_in_the_right_order(shop):
    shop.order(('bottle', 'shelf'), ('cup', 'door'), ('bottle', 'packing'))
    shop.order(('cup', 'shelf', 'urgent'))
    shop.work()
    assert shop.states() == [DONE] * 4
    assert shop.taken == [('cup', 'shelf'), ('bottle', 'shelf'), ('cup', 'door'), ('bottle', 'packing')]
    assert all(o.started and o.arrived and o.ended and '拿走' in o.why for o in shop.book.orders.values())


def test_done_means_that_somebody_took_it(shop):
    shop.takes_after = 30.0
    seen = []
    shop.clock.after(20.0, lambda: seen.append((shop.states(), shop.on_tray())))
    shop.order(('bottle', 'shelf'))
    shop.work()
    assert seen == [(['running'], 'bottle')] and shop.states() == [DONE]


def test_an_order_that_cannot_be_done_does_not_hold_up_the_others(shop):
    shop.cell.vehicle.cut_short = {'door': BLOCKED_ON_THE_WAY}
    shop.order(('bottle', 'door'), ('cup', 'shelf'))
    shop.work()
    assert shop.states() == [FAILED, DONE]
    why = shop.book[1].why
    assert '門口' in why and '擋住' in why and '放回' in why and shop.things['bottle'][0] == 'table'


def test_nobody_takes_it(shop):
    shop.nobody_at = {'door'}
    shop.order(('bottle', 'door'), ('cup', 'shelf'))
    shop.work()
    assert shop.states() == [FAILED, DONE] and '60 秒' in shop.book[1].why and '放回' in shop.book[1].why
    assert shop.things['bottle'][0] == 'table' and shop.taken == [('cup', 'shelf')]


def test_it_waits_as_long_as_there_is_nothing_else_to_do(shop):
    shop.takes_after = 900.0
    shop.order(('bottle', 'door'))
    shop.work()
    assert shop.states() == [DONE]


def test_a_new_order_ends_the_waiting(shop):
    shop.nobody_at = {'door'}
    shop.order(('bottle', 'door'))
    shop.clock.after(200.0, lambda: shop.order(('cup', 'shelf')))
    shop.work()
    assert shop.states() == [FAILED, DONE] and '沒有人拿' in shop.book[1].why


def test_called_back(shop):
    shop.nobody_at = {'door'}
    shop.order(('bottle', 'door'), ('cup', 'shelf'))
    shop.clock.after(20.0, lambda: shop.foreman.bring_back('center', by='林'))
    shop.work()
    assert shop.states() == [FAILED, DONE, DONE] and '叫回來' in shop.book[1].why
    assert abs(shop.things['bottle'][1][0] - 0.45) < 0.06 and abs(shop.things['bottle'][1][1] - 0.47) < 0.06
    assert shop.book[2].started >= shop.book[3].ended                # brought back first, then the next one


def test_only_a_drive(shop):
    shop.order((None, 'packing'), (None, 'charger'))
    shop.work()
    assert shop.states() == [DONE, DONE] and shop.cell.vehicle.trips == ['packing', 'charger']


# ---- stop
def stop_during(shop, when):
    """Someone says stop: while the arm moves, while the vehicle drives, or while it waits for a person"""
    def stop():
        shop.foreman.stop(by='林')
    if when == 'arm':
        shop.cell.arm.during = lambda: (setattr(shop.cell.arm, 'during', lambda: None), stop())
    elif when == 'waiting':
        shop.nobody_at = {'shelf'}
        shop.clock.after(10.0, stop)
    else:
        drive = shop.cell.vehicle.drive

        def stopped(place):
            if place.id == 'shelf':
                shop.cell.vehicle.drive = drive
                stop()
            return drive(place)
        shop.cell.vehicle.drive = stopped


@pytest.mark.parametrize('when', ['arm', 'driving', 'waiting'])
def test_after_a_stop_nothing_moves_until_a_person_says_so(shop, when):
    stop_during(shop, when)
    shop.order(('bottle', 'shelf'), ('cup', 'door'))
    shop.work()
    assert shop.states() == [ASK, WAITING] and '喊停' in shop.book[1].why and shop.cell.halted
    moves, trips = list(shop.cell.arm.moves), list(shop.cell.vehicle.trips)
    shop.order(('cup', 'shelf', 'urgent'))                           # may be given, but is not begun
    shop.work()
    assert (shop.cell.arm.moves, shop.cell.vehicle.trips) == (moves, trips) and shop.states() == [ASK, WAITING, WAITING]
    shop.nobody_at = set()
    if when == 'arm':
        with pytest.raises(Trouble, match='看過'):                     # it may be holding something
            shop.foreman.go_on(by='林')
        shop.work()
        assert shop.states() == [ASK, WAITING, WAITING]
        shop.foreman.let_go(by='林')
        shop.foreman.looked_at(by='林')
    if when == 'waiting':
        shop.clock.after(shop.takes_after, lambda: shop.take('shelf'))
    shop.foreman.go_on(by='林')
    shop.work()
    assert shop.states() == [DONE] * 3 and [t for t, _ in shop.taken] == ['bottle', 'cup', 'cup']


@pytest.mark.parametrize('button', ['go_on', 'looked_at', 'let_go'])
def test_the_last_word_counts(shop, button):
    """停, 繼續, and 停 again while the last step is still ending: nothing may move"""
    shop.order(('bottle', 'shelf'))
    shop.foreman.stop(by='林')
    ends, shop.cell.arm.open = shop.foreman._wait_until_it_stands, button != 'let_go'
    shop.foreman._wait_until_it_stands = lambda: (ends(), shop.foreman.stop(by='林'))
    with pytest.raises(Trouble, match='又有人喊停'):
        getattr(shop.foreman, button)(by='林')
    shop.foreman._wait_until_it_stands = ends
    shop.work()
    assert shop.cell.halted and shop.book.paused and shop.states() == [WAITING] and not shop.cell.arm.homes and shop.cell.arm.open == (button != 'let_go')
    shop.cell.arm.open = True
    shop.foreman.go_on(by='林')
    shop.work()
    assert shop.states() == [DONE]


@pytest.mark.parametrize('button', ['go_on', 'looked_at', 'let_go'])
def test_pressed_several_times_before_the_stop(shop, button):
    """All of them were pressed before somebody said 停, also those that are still waiting for their turn"""
    shop.order(('bottle', 'shelf'))
    shop.foreman.stop(by='林')
    shop.cell.arm.open = button != 'let_go'
    ends, waits, go, said = shop.foreman._wait_until_it_stands, threading.Event(), threading.Event(), []
    shop.foreman._wait_until_it_stands = lambda: (ends(), waits.set(), go.wait(5))

    def press():
        try:
            getattr(shop.foreman, button)(by='林')
        except Trouble as e:
            said.append(str(e))
    presses = [threading.Thread(target=press) for _ in range(3)]
    [t.start() for t in presses]
    assert waits.wait(5)
    time.sleep(0.05)                                            # the other two stand in line now
    shop.foreman.stop(by='王')
    go.set()
    [t.join(5) for t in presses]
    assert len(said) == 3 and all('又有人喊停' in s for s in said) and shop.cell.halted and shop.book.paused
    assert not shop.cell.arm.homes and shop.cell.arm.open == (button != 'let_go')


def test_a_stop_at_the_last_moment(shop):
    """It comes while the book writes down that the work goes on"""
    shop.order(('bottle', 'shelf'))
    shop.foreman.stop(by='林')
    resume = shop.book.resume
    shop.book.resume = lambda by: (resume(by), shop.foreman.stop(by='林'))
    with pytest.raises(Trouble, match='又有人喊停'):
        shop.foreman.go_on(by='林')
    shop.work()
    assert shop.cell.halted and shop.book.paused and shop.states() == [WAITING] and shop.foreman.needs()


def test_the_page_gets_the_last_ones_and_all_that_is_open(shop, monkeypatch):
    monkeypatch.setattr(foreman_module, 'LATEST', 2)
    shop.order(*[('cup', 'door')] * 4)
    shop.work()
    shop.foreman.stop(by='林')
    shop.order(('bottle', 'shelf'), ('cup', 'shelf'))
    assert [o['id'] for o in shop.foreman.state()['orders']] == [3, 4, 5, 6] and shop.foreman.state()['waiting'] == [5, 6]


def while_he_looks(shop, monkeypatch, what):
    """Before an order begins he looks at the table and where the vehicle stands, a second or two. Then this happens, once"""
    problem, todo = shop.foreman.problem, [what]

    def look():
        if todo:
            todo.pop()()
        return problem()
    monkeypatch.setattr(shop.foreman, 'problem', look)


def test_cancelled_while_he_looks(shop, monkeypatch):
    """Exactly what the answer asks for: read it, and cancel when it is not what was meant"""
    shop.order(('cup', 'door'), ('bottle', 'shelf'))
    while_he_looks(shop, monkeypatch, lambda: shop.foreman.cancel(1, '林'))
    shop.work()
    assert shop.states() == [CANCELLED, DONE] and shop.taken == [('bottle', 'shelf')] and not shop.cell.halted


def test_a_more_urgent_one_while_he_looks(shop, monkeypatch):
    shop.order(('cup', 'door'))
    while_he_looks(shop, monkeypatch, lambda: shop.foreman.order('bottle', 'shelf', urgent=True))
    shop.work()
    assert shop.states() == [DONE, DONE] and shop.taken == [('bottle', 'shelf'), ('cup', 'door')]


def test_a_stop_while_he_looks(shop, monkeypatch):
    """Nothing has begun, so there is nothing to ask about"""
    shop.order(('cup', 'door'))
    while_he_looks(shop, monkeypatch, lambda: shop.foreman.stop('林'))
    shop.work()
    assert shop.states() == [WAITING] and shop.cell.halted and [n['kind'] for n in shop.foreman.needs()] == ['paused']
    shop.foreman.go_on('林')
    shop.work()
    assert shop.states() == [DONE]


def test_a_stop_with_nothing_to_do(shop):
    shop.foreman.stop(by='林')
    shop.order(('bottle', 'shelf'))
    shop.work()
    assert shop.states() == [WAITING]
    shop.foreman.go_on(by='林')
    shop.work()
    assert shop.states() == [DONE]


def test_a_person_carried_it_there_by_hand(shop):
    stop_during(shop, 'driving')
    shop.order(('bottle', 'shelf'), ('cup', 'door'))
    shop.work()
    shop.foreman.finished(1, by='林')
    shop.work()
    assert shop.states() == [DONE, WAITING] and '林' in shop.book[1].why       # the machines still wait for a person
    shop.foreman.go_on(by='林')
    shop.work()
    assert shop.states() == [DONE, DONE]


def test_what_a_cancelled_order_left_on_the_vehicle_is_brought_back_first(shop):
    stop_during(shop, 'driving')
    shop.order(('bottle', 'shelf'), ('cup', 'door'))
    shop.work()
    assert shop.on_tray() == 'bottle'
    shop.foreman.cancel(1, by='林')
    shop.foreman.go_on(by='林')
    shop.work()
    assert shop.states() == [CANCELLED, DONE] and shop.things['bottle'][0] == 'table' and shop.taken == [('cup', 'door')]


# ---- a machine is out of order: the other orders must not fail one after the other
def scale_dies(shop):
    def dead():
        raise Trouble('車上的重量感測器沒有回應')
    weight = shop.cell.weight
    shop.cell.weight = dead
    return lambda: setattr(shop.cell, 'weight', weight)


def camera_dies(shop):
    def dead(camera, save=None):
        raise RuntimeError('no picture')
    look = shop.cell.eyes.look
    shop.cell.eyes.look = dead
    return lambda: setattr(shop.cell.eyes, 'look', look)


def carried_away(shop):
    shop.where.lost = True

    def back():
        with pytest.raises(Trouble, match='充電站'):        # it is not there yet
            shop.foreman.at_charger(by='林')
        shop.where.lost = False
        shop.foreman.at_charger(by='林')
    return back


def laser_dies(shop):
    shop.where.blind = True
    return lambda: setattr(shop.where, 'blind', False)


def arm_hangs(shop):
    shop.cell.arm.out_of_the_way = lambda: False

    def repaired():
        del shop.cell.arm.out_of_the_way
        shop.foreman.looked_at(by='林')
    return repaired


BROKEN = pytest.mark.parametrize('breaks, word', [(scale_dies, '重量'), (camera_dies, '相機'), (carried_away, '雷射'), (laser_dies, '雷射沒有回應'), (arm_hangs, '手臂')])


@BROKEN
def test_a_broken_machine_stops_the_line_and_loses_no_order(shop, breaks, word):
    shop.order(('bottle', 'shelf'), ('cup', 'door'), ('bottle', 'packing'))
    repair = breaks(shop)
    shop.work()
    assert shop.states() == [WAITING] * 3 and word in shop.book.paused and not shop.cell.vehicle.trips      # not even begun
    shop.work()
    assert shop.states() == [WAITING] * 3
    repair()
    shop.foreman.go_on(by='林')
    shop.work()
    assert shop.states() == [DONE] * 3


@BROKEN
def test_a_machine_breaks_in_the_middle_of_an_order(shop, breaks, word):
    shop.order(('bottle', 'shelf'), ('cup', 'door'))
    load, repair = shop.cell.load, []

    def then_it_breaks(thing):
        if not repair:
            load(thing)
            repair.append(breaks(shop))
            shop.cell.vehicle.unreachable = {'shelf'}
        else:
            load(thing)
    shop.cell.load = then_it_breaks
    shop.work()
    assert shop.states() == [ASK, WAITING] and word in shop.book[1].why
    repair[0]()
    shop.cell.vehicle.unreachable = set()
    shop.foreman.go_on(by='林')
    shop.work()
    assert shop.states() == [DONE, DONE]


def test_carried_away_while_it_waited_for_a_person(shop):
    shop.order(('bottle', 'door'), ('cup', 'shelf'))
    shop.clock.after(3.0, lambda: setattr(shop.where, 'lost', True))
    shop.work()
    assert shop.states() == [DONE, WAITING] and '雷射' in shop.book.paused and shop.cell.vehicle.trips == ['arm', 'door']


def test_go_on_says_at_once_why_it_cannot(shop):
    shop.foreman.stop(by='林')
    shop.where.lost = True
    with pytest.raises(Trouble, match='充電站'):
        shop.foreman.go_on(by='林')
    assert shop.book.paused and shop.cell.halted


def test_something_fell_off_on_the_way(shop):
    """carry.py feels it within about a second, and stops the vehicle there"""
    drive = shop.cell.vehicle.drive

    def bumpy(place):
        if place.id == 'shelf':
            shop.things['bottle'] = ('floor', (9, 9))
            return False, 'stopped'
        return drive(place)
    shop.cell.vehicle.drive = bumpy
    shop.order(('bottle', 'shelf'), ('cup', 'door'))
    shop.work()
    assert shop.states() == [ASK, WAITING] and '瓶子' in shop.book[1].why and not shop.taken


def test_something_fell_off_and_meanwhile_a_new_one_stands_on_the_table(shop):
    """The bottle on the table says nothing about the one that lies on the floor somewhere on the way"""
    drive = shop.cell.vehicle.drive

    def bumpy(place):
        if place.id == 'shelf':
            shop.things['bottle'] = ('table', AREAS['left'][0])
            return False, 'stopped'
        return drive(place)
    shop.cell.vehicle.drive = bumpy
    shop.order(('bottle', 'shelf'), ('cup', 'door'))
    shop.work()
    assert shop.states() == [ASK, WAITING] and '掉在地上' in shop.book[1].why


def test_taken_on_the_way_during_a_stop_and_the_next_one_does_not_get_onto_the_tray(shop):
    """What was loaded before the stop says nothing about the one that still stands on the table"""
    drive, load = shop.cell.vehicle.drive, shop.cell.load

    def stopped_half_way(place):
        if place.id != 'shelf':
            return drive(place)
        shop.cell.vehicle.drive = drive
        shop.foreman.stop(by='林')
        return False, 'stopped'
    shop.cell.vehicle.drive = stopped_half_way
    shop.order(('bottle', 'shelf'), ('cup', 'door'))
    shop.work()
    assert shop.states() == [ASK, WAITING] and shop.book[1].loaded
    shop.things['bottle'] = ('table', AREAS['left'][0])

    def puts_nothing_there(thing):
        shop.cell.load = load
        raise Trouble('手臂搆不到')
    shop.cell.load = puts_nothing_there
    shop.foreman.go_on(by='林')
    shop.work()
    assert shop.states() == [FAILED, DONE] and shop.book[1].why == '手臂搆不到'


@pytest.fixture
def turning(shop):
    """turning(then): the vehicle is at the shelf, but still turns to its final direction, when then() happens"""
    def turning(then):
        drive = shop.cell.vehicle.drive

        def almost_there(place):
            if place.id != 'shelf':
                return drive(place)
            shop.cell.vehicle.drive = drive
            shop.cell.vehicle.x, shop.cell.vehicle.y = shop.cell.vehicle.places['shelf'].x + 0.1, shop.cell.vehicle.places['shelf'].y
            then()
            return False, 'stopped'
        shop.cell.vehicle.drive = almost_there
    return turning


def test_taken_while_the_vehicle_still_turns(shop, turning):
    """Found in Gazebo on 2027-01-02: it was written down as 「沒有做成：杯子不在車上了，車子在半路停下來」, although the person had it"""
    turning(lambda: shop.take('shelf'))
    shop.order(('bottle', 'shelf'), ('cup', 'door'))
    shop.work()
    assert shop.states() == [DONE, DONE] and shop.taken == [('bottle', 'shelf'), ('cup', 'door')] and shop.book[1].arrived


def test_taken_in_the_last_second_of_the_drive(shop):
    """Too late for the vehicle to stop: it arrives without the bottle. Had it gone earlier, the vehicle would stand somewhere on the way"""
    drive = shop.cell.vehicle.drive

    def drives(place):
        answer = drive(place)
        shop.take(place.id)
        return answer
    shop.cell.vehicle.drive = drives
    shop.order(('bottle', 'shelf'), ('cup', 'door'))
    shop.work()
    assert shop.states() == [DONE, DONE] and shop.taken == [('bottle', 'shelf'), ('cup', 'door')]


def test_taken_in_the_moment_when_it_gives_up_waiting(shop):
    """Looking at the machines takes some seconds, and somebody may come just then"""
    shop.nobody_at = {'shelf'}
    look = shop.foreman.problem
    shop.foreman.problem = lambda: (shop.take('shelf'), look())[1]
    shop.order(('bottle', 'shelf'), ('cup', 'door'))
    shop.work()
    assert shop.states() == [DONE, DONE] and shop.taken == [('bottle', 'shelf'), ('cup', 'door')]


@pytest.mark.parametrize('program', ['goes on', 'begins again'])
def test_taken_after_a_stop_while_it_still_turned(shop, turning, program):
    """Whoever took it during the break must not get a second one"""
    turning(lambda: shop.foreman.stop(by='林'))
    shop.order(('bottle', 'shelf'), ('cup', 'door'))
    shop.work()
    assert shop.states() == [ASK, WAITING] and not shop.taken
    shop.take('shelf')
    if program == 'begins again':
        shop.book.close()
        shop.cell.cargo = None
        shop.open()
    shop.foreman.go_on(by='林')
    shop.work()
    assert shop.states() == [DONE, DONE] and shop.taken == [('bottle', 'shelf'), ('cup', 'door')]


def test_not_taken_after_a_stop_while_it_still_turned(shop, turning):
    """It is brought to its place first, and then it waits there"""
    turning(lambda: shop.foreman.stop(by='林'))
    shop.order(('bottle', 'shelf'))
    shop.work()
    shop.foreman.go_on(by='林')
    shop.work()
    assert shop.states() == [DONE] and shop.taken == [('bottle', 'shelf')] and shop.cell.vehicle.trips == ['arm', 'shelf']


def test_what_is_not_there_is_not_fetched(shop):
    shop.things['bottle'] = ('gone', (9, 9))
    shop.order(('bottle', 'shelf'), ('cup', 'door'))
    shop.work()
    assert shop.states() == [FAILED, DONE] and '沒有瓶子' in shop.book[1].why
    assert shop.cell.vehicle.trips == ['arm', 'door']                # did not even come for the bottle


def test_it_waits_a_moment_for_a_new_one(shop):
    shop.things['bottle'] = ('gone', (9, 9))
    shop.clock.after(40.0, lambda: shop.things.update(bottle=('table', (0.38, 0.62))))
    seen = []
    shop.clock.after(20.0, lambda: seen.append(shop.foreman.doing()))
    shop.order(('bottle', 'shelf'), ('cup', 'door'))
    shop.work()
    assert shop.states() == [DONE, DONE] and '補' in seen[0] and '40 秒' in seen[0]


def test_stopped_while_it_waits_for_a_new_one(shop):
    shop.things['bottle'] = ('gone', (9, 9))
    shop.clock.after(10.0, lambda: shop.foreman.stop(by='林'))
    shop.order(('bottle', 'shelf'))
    shop.work()
    assert shop.states() == [ASK] and '喊停' in shop.book[1].why


# ---- the arm misses it
@pytest.fixture
def misses(shop):
    """misses(times, then): so many times the arm comes back without the thing, and says so; then() happens meanwhile"""
    def misses(times, then=lambda: None):
        move, left = shop.cell.arm.move, [times]

        def moves(thing, start, end, others):
            shop.attempts = getattr(shop, 'attempts', 0) + 1
            if left[0]:
                left[0] -= 1
                then()
                return False, 'lower to place: cartesian fraction 0.43'
            return move(thing, start, end, others)
        shop.cell.arm.move = moves
    return misses


def test_the_arm_misses_it_once(shop, misses):
    """Seen in Gazebo on 2027-01-02: the fingers pushed the cup 7 cm away. It still stood on the table, so there is no reason to give up"""
    misses(1)
    shop.order(('cup', 'door'), ('bottle', 'shelf'))
    shop.work()
    assert shop.states() == [DONE, DONE] and shop.taken == [('cup', 'door'), ('bottle', 'shelf')] and shop.attempts == 3
    assert any('再試一次' in s for s in shop.said)


def test_the_arm_misses_it_twice(shop, misses):
    misses(2)
    shop.order(('cup', 'door'), ('bottle', 'shelf'))
    shop.work()
    assert shop.states() == [FAILED, DONE] and '試了兩次' in shop.book[1].why and shop.attempts == 3


def test_the_arm_misses_it_once_on_the_way_back(shop, misses):
    shop.nobody_at = {'door'}
    shop.order(('cup', 'door'), ('bottle', 'shelf'))
    load = shop.cell.load

    def then_it_misses(thing):
        load(thing)
        shop.cell.load = load
        misses(1)
    shop.cell.load = then_it_misses
    shop.work()
    assert shop.states() == [FAILED, DONE] and '沒有人拿，杯子已經放回' in shop.book[1].why and any('再試一次' in s for s in shop.said)


def test_the_arm_misses_it_again_and_again_on_the_way_back(shop, misses):
    """It stays on the vehicle, and nothing else can be loaded: a person has to come"""
    shop.foreman.bring_back('right', by='林')
    shop.things['cup'] = ('tray', (0.12, -0.62))
    misses(9)
    shop.order(('bottle', 'shelf'))
    shop.work()
    assert shop.states() == [ASK, WAITING] and '試了兩次' in shop.book[1].why and shop.attempts == 4


@pytest.mark.parametrize('then, state, word', [
    (lambda s: s.things.update(cup=('floor', (9, 9))), ASK, '掉在地上'), (lambda s: s.foreman.stop(by='林'), ASK, '喊停'), (lambda s: setattr(s.cell.arm, 'busy', True), ASK, '手臂'),
    (lambda s: s.things.update(cup=('tray', (0.12, -0.62))), FAILED, '放回')])
def test_no_second_try_when_something_else_is_wrong(shop, misses, then, state, word):
    misses(1, lambda: then(shop))
    shop.order(('cup', 'door'))
    shop.work()
    assert shop.states() == [state] and word in shop.book[1].why and not shop.taken
    assert not any('再試一次' in s for s in shop.said) and shop.attempts == (2 if state == FAILED else 1)          # it is put back


def test_no_second_try_when_the_vehicle_does_not_get_to_the_arm(shop):
    shop.cell.vehicle.unreachable = {'arm'}
    tries = []
    drive = shop.cell.vehicle.drive
    shop.cell.vehicle.drive = lambda place: tries.append(place.id) or drive(place)
    shop.order(('cup', 'door'))
    shop.work()
    assert shop.states() == [FAILED] and tries == ['arm']


def test_three_failures_in_a_row_are_too_many(shop):
    shop.things['bottle'] = ('gone', (9, 9))
    shop.order(('bottle', 'shelf'), ('bottle', 'door'), ('bottle', 'packing'), ('cup', 'door'))
    shop.work()
    assert shop.states() == [FAILED] * 3 + [WAITING] and '3 張' in shop.book.paused
    shop.foreman.go_on(by='林')
    shop.work()
    assert shop.states() == [FAILED] * 3 + [DONE]


def test_a_mistake_in_the_program_stops_everything(shop):
    shop.order(('bottle', 'shelf'), ('cup', 'door'))
    shop.cell.load = lambda thing: 1 / 0
    shop.work()
    assert shop.states() == [ASK, WAITING] and shop.cell.halted and '程式' in shop.book[1].why


# ---- the program ended in the middle
def test_after_a_restart_nothing_moves_by_itself(shop):
    shop.order(('bottle', 'shelf'), ('cup', 'door'))

    def dies():
        raise KeyboardInterrupt
    shop.clock.after(2.0, dies)
    with pytest.raises(KeyboardInterrupt):
        shop.work()
    shop.book.close()
    trips = list(shop.cell.vehicle.trips)
    shop.open()                                                       # the bottle is still on the vehicle, which stands at the shelf
    shop.work()
    assert shop.states() == [ASK, WAITING] and shop.cell.vehicle.trips == trips
    shop.cell.cargo = None                                            # a new program does not know what it is
    shop.foreman.go_on(by='林')
    shop.work()
    assert shop.states() == [DONE, DONE] and shop.taken == [('bottle', 'shelf'), ('cup', 'door')]
    assert len(shop.cell.arm.moves) == 2                              # the bottle was not loaded a second time


def interrupted_at_the_shelf(shop, how):
    """The bottle has arrived and waits for a person; then somebody says stop, or the program dies"""
    shop.order(('bottle', 'shelf'), ('cup', 'door'))
    if how == 'stop':
        stop_during(shop, 'waiting')
        shop.work()
    else:
        def dies():
            raise KeyboardInterrupt
        shop.nobody_at = {'shelf'}
        shop.clock.after(10.0, dies)
        with pytest.raises(KeyboardInterrupt):
            shop.work()
        shop.book.close()
        shop.open()
        shop.cell.cargo = None
    assert shop.states() == [ASK, WAITING] and shop.cell.vehicle.trips == ['arm', 'shelf']


@pytest.mark.parametrize('how', ['stop', 'restart'])
def test_taken_while_the_line_stood_still(shop, how):
    """Nobody may get a second bottle because the first one was taken during the break"""
    interrupted_at_the_shelf(shop, how)
    shop.take('shelf')
    shop.foreman.go_on(by='林')
    shop.work()
    assert shop.states() == [DONE, DONE] and shop.taken == [('bottle', 'shelf'), ('cup', 'door')] and len(shop.cell.arm.moves) == 2


@pytest.mark.parametrize('how', ['stop', 'restart'])
def test_after_the_break_it_goes_on_waiting_where_it_stands(shop, how):
    interrupted_at_the_shelf(shop, how)
    shop.nobody_at = set()
    shop.clock.after(shop.takes_after, lambda: shop.take('shelf'))
    shop.foreman.go_on(by='林')
    shop.work()
    assert shop.states() == [DONE, DONE] and shop.taken == [('bottle', 'shelf'), ('cup', 'door')]
    assert shop.cell.vehicle.trips == ['arm', 'shelf', 'arm', 'door'], 'the bottle was driven around for nothing'


def test_after_a_restart_the_arm_is_looked_at(shop):
    shop.cell.arm.out_of_the_way = lambda: False                      # it was killed in the middle of a move
    shop.book.close()
    shop.open()
    assert shop.cell.hand_full
    shop.order(('bottle', 'shelf'))
    shop.work()
    assert shop.states() == [WAITING]                                 # and no order has to fail for that
    with pytest.raises(Trouble, match='看過'):
        shop.foreman.go_on(by='林')


def test_without_the_watcher_nothing_goes_on(shop):
    shop.foreman.alone()
    shop.order(('bottle', 'shelf'))
    shop.work()
    assert shop.states() == [WAITING] and shop.cell.halted
    with pytest.raises(Trouble, match='看守'):
        shop.foreman.go_on(by='林')
    assert '看守' in shop.foreman.doing()


def test_when_the_foreman_is_broken_it_begins_nothing(shop):
    """Even when nobody could write into the book that the line is stopped"""
    shop.order(('cup', 'door'))
    shop.foreman.broken = '單子寫不進去'
    assert not shop.foreman.step() and shop.states() == [WAITING] and not shop.book.paused


def test_the_user_is_told_what_to_do(shop):
    assert shop.foreman.state()['needs'] == []
    stop_during(shop, 'arm')
    shop.order(('bottle', 'shelf'))
    shop.work()
    needs = shop.foreman.state()['needs']
    assert [n['kind'] for n in needs] == ['arm', 'order'] and '手臂' in needs[0]['text'] and '瓶子' in needs[1]['text']
