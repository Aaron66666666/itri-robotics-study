"""Sentences that ask nobody to do anything. Whatever the model makes of them: no order is written, and no call gets through the check. And the other
way round: when somebody sends the vehicle away in an unusual way, the check lets the model do it"""
import json
import re
from pathlib import Path

import pytest

import desk as desk_module
import wishes
from robot_agent.llm import ScriptedModel
from robot_agent.messages import Message, ToolCall
from site_data import Site
from words import tidy

WHO = ('它', '車子', '機器人', '自走車', '我的杯子', '杯子', '那個瓶子', '第 3 張')
WHERE = ('門口', '貨架', '包裝區')
QUESTIONS = ('{}什麼時候會到{}？', '{}什麼時候到{}', '{}幾點會到{}', '{}多久會到{}？', '{}還要多久才到{}？', '{}到{}了嗎？', '{}到{}了沒', '{}是不是去{}了？', '{}有沒有到{}？', '{}為什麼還沒到{}？',
             '{}怎麼還沒到{}', '{}怎麼沒有去{}', '{}等一下會去{}嗎？', '{}會先到{}嗎', '{}下一站是{}嗎？', '{}現在在{}嗎？', '{}在{}嗎', '{}是去{}還是回充電站了？', '{}剛剛去{}做什麼？', '{}為什麼要去{}？',
             '誰叫{}去{}的？', '{}去{}要多久？', '{}怎麼去{}的？', '{}去過{}嗎？', '{}今天去{}幾次了？', '{}離{}還有多遠？')
STATEMENTS = """我在門口 我在門口等 老闆在包裝區等 客人會去貨架 我先去門口 我先去門口等 他們去包裝區了 主管等一下會到門口 門口有人 門口的燈壞了 貨架滿了 貨架已經滿了 包裝區很忙 包裝區今天沒人 車子在門口
車子剛剛在門口停了一下 車子昨天去過貨架 杯子在貨架上 杯子已經在門口了 瓶子放在包裝區了 瓶子還在手臂那邊 第3張是去門口的 今天門口人很多 門口那邊在施工 貨架旁邊有一個箱子 路上有東西擋住，在貨架前面 充電站沒有電
充電站在哪 門口是哪裡 包裝區在貨架旁邊嗎 從門口到貨架有多遠 貨架到門口的路通嗎 剛剛送到門口的是什麼 送到門口的杯子破了 門口的杯子沒人拿 包裝區的瓶子拿錯了 貨架上有兩個杯子 我不確定要送到門口還是貨架 門口不用送了 不用去門口了
先不要去包裝區 不要再去貨架了 車子不要停在門口 別擋在門口 貨架那邊先不急 我把杯子拿到門口了 我已經把瓶子放到貨架了 我自己拿去包裝區就好 我自己去門口拿 杯子呢 瓶子呢？ 我的杯子呢 第3張呢 門口的那個呢 車子呢"""
DRIVES = {'車子去門口': 'door', '去門口': 'door', '到門口': 'door', '門口': 'door', '到門口等我': 'door', '車子來門口': 'door', '來貨架這邊': 'shelf', '開去包裝區': 'packing', '車子先到貨架再到門口': 'shelf door',
          '先去貨架，再去門口': 'shelf door', '下一站門口': 'door', '目的地包裝區': 'packing', '請到門口': 'door', '麻煩去一下貨架': 'shelf', '可以去門口嗎': 'door', '可以去門口嗎？': 'door', '能不能到包裝區': 'packing',
          '可以幫我開到貨架嗎？': 'shelf', '可不可以去門口一趟': 'door', '車子可以過去包裝區嗎': 'packing', '老闆要去門口，請車子跟著去': 'door', '跟我去門口': 'door', '載我去門口': 'door', '帶客人去包裝區': 'packing',
          '回充電站': 'charger', '回去充電': 'charger', '去充電': 'charger', '該充電了': 'charger', '車子開到門口好嗎': 'door', '車子去貨架待命': 'shelf', '派車到包裝區': 'packing', '叫車子到門口': 'door',
          '請車子去貨架那邊': 'shelf', '車子去門口，我在那裡等': 'door', '我在門口，車子過來': 'door', '我在包裝區，請過來': 'packing', '去門口看看': 'door', '往貨架開': 'shelf'}
PLACES = Site('cell').places
MORE = json.loads((Path(__file__).parent / 'only_said.json').read_text(encoding='utf-8'))
OPEN = (('cup', 'shelf'), ('bottle', 'door'), ('cup', 'packing'), ('bottle', 'packing'), ('cup', 'door'), ('bottle', 'shelf'))


@pytest.fixture
def through(shop, monkeypatch):
    """Everything that could happen after a sentence: what is in the book at once, what the rules expect, and every call that the check would let the model make"""
    for thing, place in OPEN:
        shop.book.order('deliver', thing, place, by='早班')
    shop.book.start(1)
    real, seen = desk_module.desk_policy, []
    monkeypatch.setattr(desk_module, 'desk_policy', lambda s: (seen.append((s, real(s))), seen[-1][1])[1])

    def through(text):
        seen.clear()
        desk_module.Desk(shop.foreman, lambda: ScriptedModel([Message('assistant', '好')] * 3), wait=True).hear(text, by='林')
        out = {f'written: {o.thing} {o.place}' for o in shop.book.orders.values() if o.id > len(OPEN)} | ({'stopped'} if shop.cell.halted else set())
        shop.cell.halted = False
        if seen:
            s, check = seen[-1]
            out |= {f'{t or ""}->{p}' for t, p in s.wish.steps}
            for p in s.places.values():
                out |= {f'->{p.id}'} if check('go_to', {'place': p.zh[0]}) is None else set()
                out |= {f'{t}->{p.id}' for t in desk_module.OBJECTS if check('deliver', {'object': t, 'place': p.zh[0]}) is None}
            out |= {'off the vehicle'} if check('unload', {'area': 'left'}) is None else set()
            out |= {f'{change} {o.id}' for change in ('cancel_order', 'do_first') for o in shop.book.orders.values() if check(change, {'number': o.id}) is None}
        return out
    return through


@pytest.mark.parametrize('form', QUESTIONS)
def test_a_question_moves_nothing(through, form):
    i = QUESTIONS.index(form)
    asked = [form.format(who, WHERE[(i + j) % 3]) for j, who in enumerate(WHO)]
    assert {text: out for text in asked if (out := through(text))} == {}


@pytest.mark.parametrize('text', [t.replace('第3', '第 3 ') for t in STATEMENTS.split()])
def test_telling_something_moves_nothing(through, text):
    assert through(text) == set()


@pytest.mark.parametrize('text', DRIVES)
def test_sent_away_in_other_words(through, text):
    assert through(text) == {f'->{place}' for place in DRIVES[text].split()}


@pytest.mark.parametrize('text', MORE['drives'])
def test_sent_to_the_arm(through, text):
    """「手臂」 is a place for the vehicle and also the one who works there"""
    assert through(text) - {'off the vehicle'} == set(MORE['drives'][text].split())


@pytest.mark.parametrize('text', [*MORE['by_claude'], *MORE['by_qwen']])
def test_more_of_them(through, text):
    assert through(text) == set()


@pytest.mark.parametrize('text', MORE['fetch'])
def test_there_is_no_arm_to_fetch_it(through, text):
    """「門口的杯子拿來」: not one more cup to the door"""
    assert through(text) == set()


def reading(text):
    wish = wishes.read(wishes.settled(tidy(text, PLACES), PLACES), PLACES)
    return ' '.join(f'{thing or ""}->{place}' for thing, place in wish.steps for _ in range(wish.count.get((thing, place), 1)))


@pytest.mark.parametrize('text', MORE['orders'])
def test_it_looks_like_a_remark_and_is_a_wish(text):
    assert reading(text) == MORE['orders'][text]


@pytest.mark.parametrize('text', MORE['requests'])
def test_asked_for_in_a_roundabout_way(text):
    assert (reading(text) or '-') in MORE['requests'][text]


@pytest.mark.parametrize('text', [*MORE['orders'], *MORE['requests'], *MORE['changes']])
def test_nothing_more_gets_through_than_was_asked_for(through, text):
    """The reading above is only what the rules expect. The model may understand something else, and the check must not let that pass"""
    asked = MORE['requests'].get(text) or MORE['changes'].get(text) or [MORE['orders'][text]]
    got = {re.sub(r'^(?:do_)?(first|cancel)(?:_order)? ', r'\1', c).replace('stopped', 'stop') for c in through(text) if not c.startswith('written')}
    assert got <= set(' '.join(asked).split())


def call(name, **arguments):
    return Message('assistant', '', [ToolCall('1', name, arguments)])


class Obedient:
    """A model that understands nothing and does what it is told is missing. What is in the book afterwards is what the rules have read"""
    name = 'obedient'

    def chat(self, messages, tools):
        text = messages[-1].content
        if messages[-1].role != 'user' or desk_module.LEFT_OUT not in text:
            return Message('assistant', '好')
        if m := re.search(r'取消第 (\d+) 張', text):
            return call('cancel_order', number=int(m[1]))
        if m := re.search(r'把第 (\d+) 張單排到最前面', text):
            return call('do_first', number=int(m[1]))
        if m := re.search(r'把車子開到([^，。」\s]+)', text):
            return call('go_to', place=m[1])
        m = re.search(r'把(\S+?)送到([^，。」\s]+)', text)
        return call('deliver', object=m[1], place=m[2])


@pytest.mark.parametrize('text', MORE['changes'])
def test_changes_of_orders_that_are_in_the_book(shop, text):
    shop.order(*[(t, p, 'urgent') if (t, p) == ('bottle', 'shelf') else (t, p) for t, p in OPEN])
    shop.book.start(1)
    for o in shop.book.orders.values():
        o.by = '林' if o.id in (2, 5) else '早班'
    desk_module.Desk(shop.foreman, Obedient, wait=True).hear(text, by='林')
    book = shop.book.orders.values()
    out = [f'{o.thing or ""}->{o.place}' for o in book if o.id > len(OPEN)] + [f'cancel{o.id}' for o in book if o.state == 'cancelled'] + [f'first{o.id}' for o in shop.book.waiting() if o.front] + ['stop'] * shop.cell.halted
    assert (' '.join(out) or '-') in MORE['changes'][text]
