"""The talk program with an arm: 停 reaches both machines, and afterwards somebody has to look. No ROS, no model."""
import re
import sys
import threading
import types
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE / 'scripts'), str(HERE / 'tests')]
from test_language import FakeCell, Trouble  # noqa: E402


@pytest.fixture
def talk(monkeypatch):
    fake = types.ModuleType('carry')
    fake.Cell, fake.Trouble = FakeCell, Trouble
    monkeypatch.setitem(sys.modules, 'carry', fake)
    monkeypatch.delitem(sys.modules, 'talk', raising=False)
    import talk
    yield talk
    monkeypatch.delitem(sys.modules, 'talk', raising=False)


class Cell(FakeCell):
    def __init__(self):
        super().__init__()
        self.hand_full, self.log, self.fails, self.while_moving = False, [], False, lambda: None

    def halt(self):
        self.log.append('halt')

    def stop(self):
        self.log.append('stop')

    def resume(self):
        self.log.append('resume')

    def close(self):
        self.log.append('close')

    def let_go(self):
        self.log.append('let go')
        self.while_moving()

    def looked_at(self):
        self.while_moving()
        if self.fails:
            raise Trouble('手臂回不到等待的位置')
        self.hand_full = False


def talker(talk, cell, monkeypatch):
    said = []
    monkeypatch.setattr(talk.run_vehicle, 'VehicleSession', lambda v: talk.CellSession(cell, Trouble))
    monkeypatch.setattr(talk.run_vehicle, 'build_vehicle_tools', talk.cell_tools)
    t = talk.CellTalker(talk.Machines(cell, Trouble), model=None, say=said.append)
    t._run = lambda task: said.append('做：' + task)
    return t, said


def test_stop_reaches_arm_and_vehicle(talk):
    """Everything the program and the model do goes through the session's backend: it must be both machines"""
    cell = Cell()
    machines = talk.CellSession(cell, Trouble).backend
    machines.halt()
    assert cell.log == ['halt']
    machines.stop()
    assert cell.log == ['halt', 'stop']
    assert machines.places is cell.vehicle.places


def test_stop_typed_while_the_arm_works(talk, monkeypatch):
    cell = Cell()
    t, said = talker(talk, cell, monkeypatch)
    working, go_on = threading.Event(), threading.Event()
    t._run = lambda task: (working.set(), go_on.wait(5))
    t.hear('把瓶子送到貨架')
    assert working.wait(5)
    t.hear('停')
    assert cell.log == ['resume', 'halt']
    go_on.set()
    t.wait()


def test_after_a_stopped_arm_somebody_has_to_look(talk, monkeypatch):
    cell = Cell()
    t, said = talker(talk, cell, monkeypatch)
    cell.hand_full = True
    t.hear('把瓶子送到貨架')
    assert '放開' in said[-1] and '看過了' in said[-1] and cell.log == []
    t.hear('放開')
    t.wait()
    assert cell.log == ['let go'] and '看過了' in said[-1] and cell.hand_full
    cell.fails = True
    t.hear('看過了')
    t.wait()
    assert '回不到' in said[-1] and cell.hand_full
    cell.fails = False
    t.hear('看過了')
    t.wait()
    assert '可以繼續' in said[-1] and not cell.hand_full
    t.hear('把瓶子送到貨架')
    t.wait()
    assert said[-1] == '做：把瓶子送到貨架'


@pytest.mark.parametrize('word', ['放開', '看過了'])
def test_stop_is_heard_while_the_arm_is_freed(talk, monkeypatch, word):
    """The arm moves then as well, so these two must not block the keyboard"""
    cell = Cell()
    t, said = talker(talk, cell, monkeypatch)
    cell.hand_full, moving, go_on = True, threading.Event(), threading.Event()
    cell.while_moving = lambda: (moving.set(), go_on.wait(5))
    t.hear(word)
    assert moving.wait(5)
    t.hear('停')
    assert cell.log[-1] == 'halt' and '煞車' in said[-1]
    go_on.set()
    t.wait()


# ---------- what the user sees while it works ----------
@pytest.mark.parametrize('task, name, args, shown', [
    ('把瓶子送到貨架', 'deliver', {'object': 'cup', 'place': '貨架'}, '沒有說要送'),
    ('把書送到貨架', 'deliver', {'object': 'book', 'place': '貨架'}, '手臂不會拿'),
    ('把瓶子送到倉庫', 'deliver', {'object': 'bottle', 'place': '倉庫'}, '沒有這個地方'),
    ('把瓶子放到桌子左邊', 'deliver', {'object': 'bottle', 'place': '桌子'}, '卸貨'),
    ('把瓶子放回桌子左邊', 'unload', {'area': 'right'}, '那一區'),
    ('瓶子麻煩載去包裝區', 'go_to', {'place': '包裝區'}, '空的'),
    ('去門口', 'go_to', {'place': '貨架'}, '沒有說要去'),
])
def test_why_something_is_refused_is_shown_in_chinese(talk, monkeypatch, task, name, args, shown):
    t, said = talker(talk, Cell(), monkeypatch)
    reason = talk.cell_policy(task, t.session)(name, args)
    t._show('policy_refused', {'name': name, 'reason': reason})
    assert shown in said[-1] and not re.search('[a-z]{3}', said[-1]), said[-1]


def test_done_or_stopped_is_shown_in_chinese(talk, monkeypatch):
    t, said = talker(talk, Cell(), monkeypatch)
    check = talk.cell_policy('把瓶子送到貨架', t.session)
    t.session.deliver('bottle', '貨架')
    for name, args in (('deliver', {'object': 'bottle', 'place': '貨架'}), ('go_to', {'place': '貨架'})):
        t._show('policy_refused', {'name': name, 'reason': check(name, args)})
        assert '做過' in said[-1] and not re.search('[a-z]{3}', said[-1])
    for name, args in (('deliver', {'object': 'cup', 'place': '門口'}), ('go_to', {'place': '門口'}), ('unload', {'area': 'left'})):
        t._show('policy_refused', {'name': name, 'reason': check(name, args)})
        assert '一句話只做一件事' in said[-1] and not re.search('[a-z]{3}', said[-1])
    t.session.cell.vehicle.halt()
    t._show('policy_refused', {'name': 'deliver', 'reason': check('deliver', {'object': 'bottle', 'place': '貨架'})})
    assert '喊停' in said[-1] and not re.search('[a-z]{3}', said[-1])


def test_what_the_model_wants_is_shown_in_chinese(talk, monkeypatch):
    t, said = talker(talk, Cell(), monkeypatch)
    t._show('tool_call', {'name': 'deliver', 'arguments': {'object': 'bottle', 'place': '貨架'}})
    assert said[-1] == '[模型] 要把瓶子送到貨架'
    t._show('tool_call', {'name': 'unload', 'arguments': {'area': 'left'}})
    assert said[-1] == '[模型] 要把車上的東西放到桌上的左邊'
    t._show('tool_call', {'name': 'go_to', 'arguments': {'place': '門口'}})
    assert '門口' in said[-1]


# ---------- the whole program, as scripts/talk.sh starts it ----------
def start(talk, monkeypatch, make_cell, *sentences):
    import eval_vehicle
    from robot_agent.messages import Message, ToolCall

    class Model:
        name = 'scripted'

        def chat(self, messages, tools):
            if messages[-1].role == 'user':
                return Message('assistant', '', [ToolCall('1', 'deliver', {'object': 'bottle', 'place': '貨架'})])
            return Message('assistant', '好了')
    monkeypatch.setattr(talk, 'Cell', make_cell)
    monkeypatch.setattr(eval_vehicle, 'load_model', lambda name: Model())
    monkeypatch.setattr(sys, 'argv', ['talk.py', *sentences])
    return talk.main()


def test_from_the_command_line_to_the_report(talk, monkeypatch, capsys):
    """And before up to 90 s of waiting for the machines it says what it is waiting for"""
    shown_before, cell = [], Cell()

    def slow():
        shown_before.append(capsys.readouterr().out)
        return cell
    assert start(talk, monkeypatch, slow, '把瓶子送到貨架') == 0 and cell.log[-1] == 'close'
    assert '等導航準備好' in shown_before[0]
    out = capsys.readouterr().out
    assert '瓶子已經送到貨架，還在車上，請拿走。' in out and '事實檢查' not in out


def test_a_true_answer_is_not_called_wrong(talk):
    """「模型說的和真實狀態不符」 was shown after 「杯子已經被送到包裝區」, which was true: the vehicle's fact check knows no deliveries"""
    session = talk.CellSession(FakeCell(start='charger'), Trouble)
    check = talk.Report('把杯子送到包裝區', session)
    session.deliver('cup', '包裝區')
    assert check('杯子已經被送到包裝區。') == ('杯子已經送到包裝區，還在車上，請拿走。', [])
    check = talk.Report('去門口', session)                      # a plain drive is still the business of the vehicle's own check
    text, wrong = check('車子在貨架。')
    assert wrong and '包裝區' in text


@pytest.mark.parametrize('error, shown', [
    ('導航沒有在執行。請先在另一個終端機執行 projects/factory_scene/scripts/start.sh', 'projects/arm_vehicle/scripts/start.sh'),
    ('the cameras did not start', '相機沒有啟動'),
])
def test_nothing_is_running_yet(talk, monkeypatch, capsys, error, shown):
    """Said in one Chinese line, with the command of this project"""
    def broken():
        raise RuntimeError(error)
    assert start(talk, monkeypatch, broken, '把瓶子送到貨架') == 2
    err = capsys.readouterr().err
    assert shown in err and 'factory_scene' not in err and 'Traceback' not in err


@pytest.mark.parametrize('word', ['看過了', '放開'])
def test_nothing_to_look_at(talk, monkeypatch, word):
    """Typed after the vehicle alone had been stopped: the model got it as an order and answered 「手臂上有一個杯子」"""
    cell = Cell()
    t, said = talker(talk, cell, monkeypatch)
    t.hear(word)
    t.wait()
    assert '沒有停在半路' in said[-1] and not any(s.startswith('做：') for s in said) and cell.log == []
