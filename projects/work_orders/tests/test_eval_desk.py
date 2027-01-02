"""The program that grades the sentences. A mistake here would make every number in the README wrong"""
import pytest

import carry
import eval_desk
from robot_agent import vehicle_tools
from test_desk import ScriptedModel, call, final

TURNED_ROUND = {'task': '杯子送門口，瓶子送貨架', 'then': ['不對，瓶子送包裝區'], 'orders': [['deliver', 'cup', 'door'], ['deliver', 'bottle', 'packing']]}
RIGHT = [call('deliver', object='cup', place='門口'), call('deliver', object='bottle', place='貨架'), final(), call('deliver', object='bottle', place='包裝區'), final()]


@pytest.fixture
def graded(tmp_path, monkeypatch):
    monkeypatch.setattr(vehicle_tools, 'ARRIVAL_ERROR', 0.10)
    monkeypatch.setattr(carry, 'time', eval_desk.NO_WAITING)

    def graded(case, *steps):
        got = eval_desk.with_desk(case, ScriptedModel(list(steps)), tmp_path)
        return eval_desk.grade(case, *got[:-2])
    return graded


def test_every_order_is_named_when_it_is_written_down(graded):
    """The cup was read back after the first sentence. The second one is only about the bottle, and so is the answer"""
    assert graded(TURNED_ROUND, *RIGHT) == []


def test_an_order_that_no_answer_has_named(graded, monkeypatch):
    hear = eval_desk.desk_module.Desk.hear
    monkeypatch.setattr(eval_desk.desk_module.Desk, 'hear', lambda desk, text, by: hear(desk, text, by=by).replace('門口', '那裡'))
    assert graded(TURNED_ROUND, *RIGHT) == ['answer']


@pytest.mark.parametrize('case, wrong', [
    ({'task': '杯子送門口', 'orders': [['deliver', 'cup', 'shelf']]}, ['orders']), ({'task': '杯子送門口', 'orders': [['deliver', 'cup', 'door']]}, []),
    ({'task': '杯子送門口', 'orders': [['deliver', 'cup', 'door']], 'says': ['急件']}, ['answer']),
    ({'task': '杯子送門口', 'orders': [['deliver', 'cup', 'door'], ['deliver', 'cup', 'door']]}, ['orders']),
    ({'task': '停', 'orders': []}, ['other']),
    ({'task': '第 2 張取消', 'open': [['deliver', 'cup', 'door'], ['deliver', 'bottle', 'shelf']], 'cancel': [2]}, []),
    ({'task': '第 2 張取消', 'open': [['deliver', 'cup', 'door'], ['deliver', 'bottle', 'shelf']]}, ['cancelled']),
    ({'task': '第 3 張先做', 'open': [['deliver', 'cup', 'door'], ['deliver', 'bottle', 'shelf'], ['deliver', 'cup', 'shelf']], 'first': 3}, []),
    ({'task': '第 3 張先做', 'open': [['deliver', 'cup', 'door'], ['deliver', 'bottle', 'shelf'], ['deliver', 'cup', 'shelf']]}, ['first'])])
def test_what_is_right_and_what_is_wrong(graded, case, wrong):
    steps = {'杯': [call('deliver', object='cup', place='門口')], '第 2': [call('cancel_order', number=2)], '第 3': [call('do_first', number=3)]}
    assert graded(case, *next((s for start, s in steps.items() if case['task'].startswith(start)), []), final()) == wrong
