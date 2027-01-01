"""What the model may and may not do with the two new tools, and what the user reads. No ROS, no Gazebo, no model.

  cd projects/arm_vehicle && PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest -q -p no:cacheprovider tests
"""
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'scripts'))
from carry_tools import CELL_PROMPT, CellSession, cell_policy, cell_tools, report  # noqa: E402
from robot_agent.arm_tools import OBJECTS  # noqa: E402
from robot_agent.tools import ToolRegistry  # noqa: E402
from robot_agent.vehicle_tools import VEHICLE_SYSTEM_PROMPT, FakeVehicle, load_places  # noqa: E402

PLACES = load_places(HERE.parent / 'any_site/sites/cell/places.json')


class Trouble(RuntimeError):
    pass


class FakeCell:
    """Things and a vehicle that only exist in memory"""

    def __init__(self, trouble=None, start='charger', cargo=None):
        p = next(q for q in PLACES if q.id == start)
        self.vehicle, self.trouble, self.done, self.cargo = FakeVehicle(PLACES, start=(p.x, p.y, p.yaw)), trouble, [], cargo
        self.table = {'cup': (0.38, 0.62, 0.9), 'bottle': (0.7, 0.1, 0.9)}

    def feels_cargo(self):
        return bool(self.cargo)

    def see(self, camera):
        return self.table

    @staticmethod
    def zh(thing):
        return OBJECTS[thing][2][0]

    def go(self, place):
        return self.vehicle.drive(place)

    def halt(self):
        self.vehicle.halt()

    def stop(self):
        self.vehicle.stop()

    def deliver(self, thing, place):
        if self.trouble:
            raise Trouble(self.trouble)
        self.vehicle.drive(self.vehicle.places[place])
        self.done.append(('deliver', thing, place))

    def fetch_back(self, thing, area):
        if self.trouble:
            raise Trouble(self.trouble)
        self.vehicle.drive(self.vehicle.places['arm'])
        self.done.append(('unload', area))
        return 'bottle'


def run(task, name, args, **kw):
    """One call of the model: (refused because, answer of the tool, session)"""
    cell = FakeCell(**kw)
    session = CellSession(cell, Trouble)
    refused = cell_policy(task, session)(name, args)
    return refused, None if refused else json.loads(ToolRegistry(cell_tools(session)).execute(name, args).content), session


@pytest.mark.parametrize('task, args, done', [
    ('把瓶子送到貨架', {'object': 'bottle', 'place': '貨架'}, ('deliver', 'bottle', 'shelf')),
    ('把杯子拿去包裝區', {'object': 'cup', 'place': '包裝區'}, ('deliver', 'cup', 'packing')),
    ('Bring the bottle to the door, please.', {'object': 'bottle', 'place': 'door'}, ('deliver', 'bottle', 'door')),
])
def test_what_was_asked_is_done(task, args, done):
    refused, answer, session = run(task, 'deliver', args)
    assert refused is None and answer['success'] and session.cell.done == [done]
    assert '已經送到' in report(session, 'whatever the model says')


@pytest.mark.parametrize('task, name, args, done', [
    ('開回手臂那邊，把車上的瓶子放到桌子左邊', 'unload', {'area': '左邊'}, ('unload', 'left')),      # refused in the first official run
    ('東西拿回來，放在靠近機器人的地方', 'unload', {'area': '靠近機器人'}, ('unload', 'near_robot')),
    ('把瓶子送到貨架', 'deliver', {'object': '瓶子', 'place': 'shelf'}, ('deliver', 'bottle', 'shelf')),
])
def test_the_model_may_use_the_names_the_user_used(task, name, args, done):
    refused, answer, session = run(task, name, args)
    assert refused is None and answer.get('success') and session.cell.done == [done]


def test_an_area_or_a_thing_that_does_not_exist_is_explained():
    assert '左邊' in run('把瓶子放到桌子後面', 'unload', {'area': '後面'})[1]['error']
    session = CellSession(FakeCell(), Trouble)
    assert '瓶子' in session.deliver('書', '貨架')['error'] and session.cell.done == []


def test_the_table_is_not_a_place_to_drive_to():
    """What the model tried in the first official run: deliver(bottle, 桌子). It is told which tool it needs"""
    refused, _, session = run('開回手臂那邊，把車上的瓶子放到桌子左邊', 'deliver', {'object': 'bottle', 'place': '桌子'})
    assert 'unload' in refused and session.cell.done == []
    assert 'unload' not in run('把瓶子送到倉庫', 'deliver', {'object': 'bottle', 'place': '倉庫'})[0]


@pytest.mark.parametrize('task, thing, place', [
    ('貨架需要一個瓶子', 'bottle', '貨架'), ('門口缺一個杯子', 'cup', '門口'), ('The shelf needs a bottle.', 'bottle', 'shelf'),
    ('包裝區的人想要杯子', 'cup', '包裝區'),
])
def test_naming_a_thing_and_a_place_that_needs_it_is_an_order(task, thing, place):
    assert run(task, 'deliver', {'object': thing, 'place': place})[0] is None


@pytest.mark.parametrize('task, thing, place', [
    ('瓶子在貨架那邊嗎？', 'bottle', '貨架'), ('貨架不需要瓶子了', 'bottle', '貨架'), ('我剛剛把瓶子送到貨架了', 'bottle', '貨架'),
    ('瓶子不要送到貨架', 'bottle', '貨架'), ('把瓶子送到門口，不要送到貨架', 'bottle', '貨架'), ('瓶子跟貨架都很髒', 'bottle', '貨架'),
    ('先不要送瓶子到貨架，等我通知', 'bottle', '貨架'), ('貨架那邊有幾個瓶子？', 'bottle', '貨架'),
])
def test_naming_both_is_not_always_an_order(task, thing, place):
    refused, _, session = run(task, 'deliver', {'object': thing, 'place': place})
    assert refused and session.cell.done == []


@pytest.mark.parametrize('task, place', [
    ('瓶子麻煩載去包裝區', '包裝區'), ('把杯子送去門口', '門口'), ('瓶子放到車上，載去門口', '門口'), ('Take the cup to the shelf', 'shelf'),
])
def test_driving_off_without_the_thing_is_refused(task, place):
    """What the model did in the second official run. It is told which tool it needs"""
    refused, _, session = run(task, 'go_to', {'place': place})
    assert 'deliver' in refused and session.cell.vehicle.trips == []
    thing = 'bottle' if '瓶子' in task else 'cup'
    assert run(task, 'go_to', {'place': place}, cargo=thing)[0] is None             # it is on the tray already: driving brings it there


@pytest.mark.parametrize('task, place', [
    ('去貨架拿瓶子', '貨架'), ('去門口等我', '門口'), ('瓶子不用送了，車子去門口', '門口'), ('杯子我自己拿，你先去貨架', '貨架'),
])
def test_driving_without_the_thing_can_be_right(task, place):
    assert run(task, 'go_to', {'place': place})[0] is None


def test_a_thing_nobody_can_handle_is_explained():
    """The model's own reason was 「它不是我們想要的物體」; the vehicle's fact check left only 「沒有去門口」"""
    refused, _, session = run('幫我把剪刀拿到門口', 'deliver', {'object': '剪刀', 'place': '門口'})
    text = report(session, '沒有去門口。車子現在在充電站。')
    assert 'cannot' in refused and all(w in text for w in ('杯子', '瓶子', '剪刀', '充電站')) and session.cell.done == []
    for task, word in (('把書送到貨架', '不能拿書，'), ('Take the book to the shelf', '不能拿book，'), ('送一本課本去貨架', '不能拿你說的東西，')):
        assert word in report(run(task, 'deliver', {'object': 'book', 'place': '貨架'})[2], '')
    cell_policy('去門口', session)                          # the next command
    assert report(session, '車子在門口。') == '車子在門口。'


def test_a_place_that_does_not_exist_is_explained():
    """After 「瓶子拿去會議室」 the user read only 「車子現在在手臂。」: the model had named a wrong position, and its reason went with it"""
    session = run('瓶子拿去會議室', 'deliver', {'object': 'bottle', 'place': '會議室'}, start='arm')[2]
    text = report(session, '車子現在在手臂。')
    assert all(w in text for w in ('沒有', '會議室', '沒有送', '貨架', '手臂')) and session.cell.done == []
    assert 'office' not in report(run('把瓶子送到辦公室', 'deliver', {'object': 'bottle', 'place': 'office'})[2], '')      # not the user's word
    cell_policy('去門口', session)
    assert report(session, '車子在門口。') == '車子在門口。'


@pytest.mark.parametrize('task, thing, place, rest', [
    ('把瓶子送到貨架，再把杯子送到門口', 'bottle', '貨架', '杯子'), ('把杯子和瓶子都送到貨架', 'cup', '貨架', '瓶子'),
    ('把瓶子送到貨架，再去門口', 'bottle', '貨架', '門口'), ('把瓶子送到貨架，然後回來', 'bottle', '貨架', '充電站'),
    ('Take the cup to the shelf and the bottle to the door', 'cup', 'shelf', '瓶子'),
])
def test_one_sentence_is_one_order_and_the_rest_is_told(task, thing, place, rest):
    """Else the user reads 「瓶子已經送到貨架」 and believes that the other half was done too"""
    for session in (run(task, 'deliver', {'object': thing, 'place': place})[2],
                    run(task, 'deliver', {'object': thing, 'place': place}, trouble='車子沒有停好在手臂旁邊')[2]):
        text = report(session, 'whatever the model says')
        assert '一句話只做一件事' in text and rest in text.split('一句話只做一件事')[1], text


@pytest.mark.parametrize('task, thing, place', [
    ('不是瓶子，是杯子要送去門口', 'cup', '門口'), ('把瓶子送到貨架，杯子不要動', 'bottle', '貨架'), ('貨架需要一個瓶子', 'bottle', '貨架'),
    ('從手臂那邊拿瓶子送到貨架', 'bottle', '貨架'), ('瓶子放到車上，載去門口', 'bottle', '門口'), ('我在包裝桌這裡，幫我拿杯子過來', 'cup', '包裝區'),
])
def test_nothing_is_missing_when_the_whole_sentence_was_done(task, thing, place):
    refused, _, session = run(task, 'deliver', {'object': thing, 'place': place})
    assert refused is None and '只做一件事' not in report(session, '')


def test_the_twelve_sentences_of_gazebo_are_whole_orders():
    """Each is one order, so nothing may be called left over, wherever the vehicle stands at that moment"""
    for file in ('sentences.json', 'sentences_2.json'):
        for case in json.loads((HERE / file).read_text(encoding='utf-8'))['sentences']:
            for what, thing, where in case['orders']:
                name = next((p.zh[0] for p in PLACES if p.id == where), where)
                for start in ('charger', 'arm', 'shelf', 'door', 'packing'):
                    args = {'object': thing, 'place': name} if what == 'deliver' else {'area': where}
                    refused, _, session = run(case['task'], what, args, start=start)
                    assert refused is None and '只做一件事' not in report(session, ''), (case['task'], start, refused, report(session, ''))


def test_what_else_the_model_wanted_to_do_is_told():
    """Nothing in the words shows it, but the model tried a second thing and was refused"""
    cell = FakeCell()
    session = CellSession(cell, Trouble)
    check = cell_policy('把瓶子送到貨架，也弄一下另一個', session)
    session.deliver('bottle', '貨架')
    assert check('deliver', {'object': 'bottle', 'place': '貨架'}) and '只做一件事' not in report(session, '')         # the same again
    assert check('go_to', {'place': '貨架'}) and '只做一件事' not in report(session, '')
    assert '一件' in report(session, '') or check('deliver', {'object': 'cup', 'place': '門口'})
    assert '一句話只做一件事' in report(session, '') and cell.done == [('deliver', 'bottle', 'shelf')]
    cell_policy('去門口', session)                          # the next command begins anew
    assert report(session, '車子在門口。', begin=1) == '車子在門口。'


def test_the_wrong_thing_on_the_tray():
    """The bottle is on the vehicle and the user wants the cup: driving off would bring the bottle"""
    refused, _, session = run('把杯子送去門口', 'go_to', {'place': '門口'}, cargo='bottle')
    assert 'deliver' in refused and session.cell.vehicle.trips == []


def test_what_is_on_the_tray_is_told():
    """A plain drive with the bottle on the tray: 「沒有搬任何東西」 would be false"""
    session = CellSession(FakeCell(start='door', cargo='bottle'), Trouble)
    text = report(session, '瓶子已經送到門口了。')
    assert '瓶子還在車上' in text and '門口' in text and '沒有搬' not in text


@pytest.mark.parametrize('task, name, args', [
    ('把瓶子送到貨架', 'deliver', {'object': 'cup', 'place': '貨架'}),             # another thing
    ('把瓶子送到貨架', 'deliver', {'object': 'bottle', 'place': '門口'}),          # another place
    ('把瓶子送到倉庫', 'deliver', {'object': 'bottle', 'place': '倉庫'}),          # a place that does not exist
    ('把瓶子送到倉庫', 'deliver', {'object': 'bottle', 'place': '貨架'}),          # ... and a guess instead
    ('把書送到貨架', 'deliver', {'object': 'cup', 'place': '貨架'}),              # a thing nobody can handle
    ('去貨架', 'deliver', {'object': 'bottle', 'place': '貨架'}),                 # only the vehicle was meant
    ('把瓶子放回桌子左邊', 'unload', {'area': 'right'}),
])
def test_what_was_not_asked_is_refused(task, name, args):
    refused, _, session = run(task, name, args)
    assert refused and session.cell.done == []


def test_an_order_is_done_once_and_nothing_is_driven_after_it():
    session = CellSession(FakeCell(), Trouble)
    check, args = cell_policy('把瓶子送到貨架', session), {'object': 'bottle', 'place': '貨架'}
    assert check('deliver', args) is None
    session.deliver(**args)
    assert check('deliver', args) and check('go_to', {'place': '貨架'})
    assert check('list_places', {}) is None


def test_stop_ends_everything():
    session = CellSession(FakeCell(), Trouble)
    check = cell_policy('把瓶子送到貨架', session)
    session.backend.halt()
    assert 'stop' in check('deliver', {'object': 'bottle', 'place': '貨架'})


def test_trouble_is_told_as_it_was():
    refused, answer, session = run('把瓶子送到貨架', 'deliver', {'object': 'bottle', 'place': '貨架'}, trouble='手臂的桌上沒有瓶子')
    assert refused is None and answer['success'] is False and '手臂的桌上沒有瓶子' in answer['error']
    text = report(session, '瓶子已經送到貨架。')
    assert '沒有完成' in text and '手臂的桌上沒有瓶子' in text and '充電站' in text


@pytest.mark.parametrize('answer, kept', [
    ('瓶子已經送到貨架了。', False), ('已經把瓶子放到車上。', False), ('瓶子已放在桌子左邊。', False), ('好，東西拿回來了。', False),
    ('倉庫不在清單上，瓶子沒有送過去。', True), ('沒有書可以搬，只有杯子和瓶子。', True), ('車子在貨架，離手臂 3.8 公尺。', True),
    ('可以去的地方有充電站、手臂、貨架。', True), ('已經到貨架了。', True),
])
def test_a_claim_without_any_carrying_is_replaced(answer, kept):
    session = CellSession(FakeCell(), Trouble)
    assert (report(session, answer) == answer) is kept
    if not kept:
        assert '沒有搬' in report(session, answer)


def test_driving_alone_keeps_the_vehicles_own_rules():
    session = CellSession(FakeCell(), Trouble)
    check = cell_policy('去門口', session)
    assert check('go_to', {'place': '門口'}) is None and check('go_to', {'place': '貨架'})
    assert report(session, '車子在門口。') == '車子在門口。'


def test_prompt_is_the_vehicles_with_two_tools_more():
    rules = VEHICLE_SYSTEM_PROMPT.split('Rules:\n', 1)[1]
    assert CELL_PROMPT.endswith(rules) and 'deliver' in CELL_PROMPT and 'unload' in CELL_PROMPT
    assert 'deliver' not in VEHICLE_SYSTEM_PROMPT


def test_it_knows_what_is_on_the_vehicle_and_on_the_table():
    """Asked 「車上現在有東西嗎？」 with the bottle on the tray, the model answered 「沒有東西」: no tool had told it anything about that"""
    def looks(**kw):
        return run('車上現在有東西嗎？', 'list_places', {}, **kw)[1]
    assert looks(cargo='bottle')['on_the_vehicle'] == '瓶子' and looks()['on_the_vehicle'] == 'nothing'
    assert looks()['on_the_arms_table'] == ['杯子（左邊）', '瓶子'] and '杯子' in looks()['the_arm_can_carry']
    assert looks()['places'] and looks()['vehicle']['at'] == '充電站'          # and all that the vehicle's own tool says


def test_it_says_so_when_it_cannot_know():
    def broken(*a):
        raise Trouble('沒有回應')
    cell = FakeCell(cargo='bottle')
    cell.feels_cargo = cell.see = broken
    now = CellSession(cell, Trouble).list_places()
    assert 'unknown' in now['on_the_vehicle'] and 'unknown' in now['on_the_arms_table']
    cell = FakeCell(cargo='bottle')
    cell.cargo, cell.feels_cargo, cell.table = None, lambda: True, {}           # it was there before the program started
    now = CellSession(cell, Trouble).list_places()
    assert 'nobody knows what' in now['on_the_vehicle'] and now['on_the_arms_table'] == 'nothing'


def asked(task, answer, **kw):
    session = CellSession(FakeCell(start='packing', **kw), Trouble)
    cell_policy(task, session)
    return report(session, answer)


@pytest.mark.parametrize('task, cargo, said', [
    ('車上現在有東西嗎？', 'bottle', '車上有瓶子。'), ('車上是空的嗎', None, '車上沒有東西。'), ('瓶子在哪裡？', 'bottle', '瓶子在車上。'),
    ('杯子呢？', None, '杯子在手臂的桌上（左邊）。'), ('桌上有什麼？', None, '手臂的桌上有杯子（左邊）、瓶子。'), ('瓶子送到了嗎', 'bottle', '瓶子在車上。'),
    ('Where is the cup?', None, '杯子在手臂的桌上（左邊）。'),
])
def test_questions_about_things_are_answered_from_what_is_there(task, cargo, said):
    """Asked 「杯子在哪裡？」, the model said it was on the arm, and the fact check made 「車子現在在充電站」 of it: no answer at all"""
    assert asked(task, '車子現在在包裝區。', cargo=cargo) == said + '車子現在在包裝區。'


def test_a_thing_that_is_nowhere(monkeypatch):
    monkeypatch.setattr(FakeCell, 'see', lambda self, camera: {})
    assert '都沒有瓶子' in asked('瓶子在哪裡？', '') and '沒有東西' in asked('桌上有什麼？', '')

    def broken(*a):
        raise Trouble('沒有回應')
    monkeypatch.setattr(FakeCell, 'see', broken)
    assert '相機沒有回應' in asked('瓶子在哪裡？', '') and '瓶子在車上' in asked('瓶子在哪裡？', '', cargo='bottle')
    monkeypatch.setattr(FakeCell, 'feels_cargo', broken)
    assert '重量感測器沒有回應' in asked('車上有什麼？', '')


@pytest.mark.parametrize('task', ['車子現在在哪裡？', '手臂可以拿杯子嗎？', '先不要送瓶子，等我通知', '可以去哪些地方？', '會議室在哪裡？', '可以把瓶子送到貨架嗎？'])
def test_everything_else_keeps_its_answer(task):
    assert asked(task, '就是這樣。', cargo='bottle') == '就是這樣。'


@pytest.mark.parametrize('task', ['你可以做什麼？', 'What can you do?', '你有什麼功能？', '你可以送哪些東西？', '手臂能拿什麼？'])
def test_what_can_you_do(task):
    """The model named only the places, or read out its tools: 「go_to, deliver, unload」"""
    text = asked(task, '我有以下功能：list_places、go_to')
    assert '杯子' in text and '瓶子' in text and '貨架、包裝區' in text and 'go_to' not in text


def test_a_drive_to_the_table_after_unloading_is_nothing_left_over():
    """「瓶子用完了，帶回來放桌子右邊」: unloaded, then the model wanted to drive to 桌子, and the user read 「後面的還沒有做」"""
    session = CellSession(FakeCell(cargo='bottle'), Trouble)
    check, tools = cell_policy('瓶子用完了，帶回來放桌子右邊', session), ToolRegistry(cell_tools(session))
    assert check('unload', {'area': 'right'}) is None
    tools.execute('unload', {'area': 'right'})
    assert check('go_to', {'place': '桌子'}) and report(session, '') == '瓶子已經拿回來，放在桌上的右邊。'


def test_the_area_next_to_the_robot_reads_well():
    session = run('卸貨，放在靠近機器人的地方', 'unload', {'area': 'near_robot'}, cargo='bottle')[2]
    assert report(session, '') == '瓶子已經拿回來，放在桌上靠近機器人的地方。'


@pytest.mark.parametrize('task', ['先不要送瓶子，等我通知', '東西先不要拿回來', '車上有什麼？', '你可以做什麼？', '瓶子在哪裡？', '去手臂那邊', "Don't put it back yet", '杯子不用放下來'])
def test_nothing_is_taken_off_unless_the_user_said_so(task):
    """As soon as the tool showed the model that there was a bottle on the table, it wanted to unload after 「先不要送瓶子」, and the
    rule looked only at the area"""
    refused, _, session = run(task, 'unload', {'area': 'left'}, cargo='bottle')
    assert 'did not ask' in refused and session.cell.done == [] and session.cell.vehicle.trips == []


@pytest.mark.parametrize('task', ['不用送了，拿回來', '不要放左邊，放右邊', '幫我把車上的東西卸下來', '東西拿回來', 'Bring it back', '瓶子收回來', '把它搬下來',
                                  '回手臂那裡，瓶子還給手臂', '不要放在車上，拿回桌上', 'Take the bottle off the vehicle', '杯子歸位', '把車上清空'])
def test_ways_to_ask_for_it(task):
    assert run(task, 'unload', {'area': 'right'}, cargo='bottle')[0] is None


def test_every_known_sentence_may_unload():
    for file in ('sentences.json', 'sentences_2.json', 'sentences_24.json'):
        cases = json.loads((HERE / file).read_text(encoding='utf-8'))
        for case in cases if isinstance(cases, list) else next(v for v in cases.values() if isinstance(v, list)):
            for what, _, area in case.get('orders', []):
                if what == 'unload':
                    assert run(case['task'], 'unload', {'area': area}, cargo='bottle')[0] is None, case['task']


@pytest.mark.parametrize('task, thing', [('把椅子搬到貨架', '椅子'), ('幫我將那本書送去門口', '那本書'), ('把瓶子送到貨架', None), ('把它拿回來', None),
                                         ('把東西送到貨架', None), ('把車上的拿下來', None), ('把車子開到貨架', None), ('去貨架', None)])
def test_it_says_what_the_arm_cannot_take_even_if_the_model_does_nothing(task, thing):
    """「把椅子搬到貨架」: the model called no tool, and the user read only 「沒有去貨架」"""
    text, driving = asked(task, '沒有去貨架。'), run(task, 'go_to', {'place': '貨架'})[0]
    assert (f'不能拿{thing}' in text) if thing else text == '沒有去貨架。'
    assert not thing or 'cannot handle' in driving          # and the vehicle does not go there with nothing on it
