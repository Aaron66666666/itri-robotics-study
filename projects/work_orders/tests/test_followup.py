"""The desk asks something back, and the answer is short. It has to become the sentence the person means, or stay a sentence of its own"""
import pytest

from book import CANCELLED, WAITING
import desk as desk_module
import followup
from robot_agent.llm import ScriptedModel
from robot_agent.messages import Message, ToolCall


@pytest.fixture
def desk(shop):
    """Orders: 1 bottle to the shelf (is being done), 2 cup to the door, 3 bottle to the door, 4 cup to packing. The model does nothing by itself"""
    shop.order(('bottle', 'shelf'), ('cup', 'door'), ('bottle', 'door'), ('cup', 'packing'))
    shop.book.start(1)
    d = desk_module.Desk(shop.foreman, lambda: ScriptedModel([Message('assistant', '好')] * 40), wait=True)
    d.book = shop.book
    return d


def call(name, **arguments):
    return Message('assistant', '', [ToolCall('1', name, arguments)])


@pytest.mark.parametrize('sentence, asked, answer, becomes', [
    # which order
    ('取消杯子的單', '要取消哪一張', '第 2 張', '第 2 張取消'),
    ('取消杯子的單', '要取消哪一張', '2', '第 2 張取消'),
    ('取消杯子的單', '要取消哪一張', '四號', '第 4 張取消'),
    ('取消杯子的單', '要取消哪一張', '包裝區的那張', '第 4 張取消'),
    ('取消杯子的單', '要取消哪一張', '門口的', '第 2 張取消'),
    ('取消杯子的單', '要取消哪一張', '最後那張', '第 4 張取消'),
    ('取消杯子的單', '要取消哪一張', '都取消', '第 2、4 張取消'),
    ('取消杯子的單', '要取消哪一張', '兩張都不要了', '第 2、4 張取消'),
    ('取消杯子的單', '要取消哪一張', '全部', '第 2、4 張取消'),
    ('取消杯子的單', '要取消哪一張', '第 2 張跟第 4 張', '第 2、4 張取消'),
    ('杯子那張先做', '要先做哪一張', '第 4 張好了', '第 4 張先做'),
    ('把單子改送貨架', '要改哪一張', '第 3 張', '第 3 張改送貨架'),
    ('把單子改送貨架', '要改哪一張', '包裝區那張', '第 4 張改送貨架'),
    # one of two
    ('杯子送門口還是貨架', '要哪一個', '門口', '杯子送門口'),
    ('杯子送門口還是貨架', '要哪一個', '去貨架好了', '杯子送貨架'),
    ('杯子送門口還是貨架', '要哪一個', '都要', '杯子送門口和貨架'),
    ('急件，送杯子還是瓶子到包裝區', '要哪一個', '瓶子吧', '急件，送瓶子到包裝區'),
    # how many
    ('送幾個瓶子到門口', '是幾個', '兩個', '送2 個瓶子到門口'),
    ('送幾個瓶子到門口', '是幾個', '3', '送3 個瓶子到門口'),
    ('送一些瓶子到門口', '是幾個', '要四個', '送4 個瓶子到門口'),
    # where
    ('我要一個杯子', '杯子要送到哪裡', '包裝區', '杯子送到包裝區'),
    ('急件！我要兩個杯子', '杯子要送到哪裡', '送到門口', '急件，2 個杯子送到門口'),
    ('我要一個杯子', '杯子要送到哪裡', '去門口', '杯子送到門口'),
    ('我要一個杯子', '杯子要送到哪裡', '放門口就好', '杯子送到門口'),
    ('我要一個杯子', '杯子要送到哪裡', '三樓', '杯子送到三樓'),
    ('我要杯子跟瓶子', '要送到哪裡', '貨架', '杯子和瓶子送到貨架'),
    # what
    ('把東西送到貨架', '要送什麼到貨架', '瓶子', '瓶子送到貨架'),
    ('把東西送到貨架', '要送什麼到貨架', '兩個瓶子', '兩個瓶子送到貨架'),
    ('急，把東西送到貨架', '要送什麼到貨架', '杯子啊', '急件，杯子送到貨架'),
])
def test_a_short_answer(desk, sentence, asked, answer, becomes):
    assert asked in desk.hear(sentence, by='林')
    desk.hear(answer, by='林')
    assert desk.session.task == becomes


@pytest.mark.parametrize('sentence, new', [
    ('取消杯子的單', '瓶子送貨架'), ('取消杯子的單', '第 3 張先做'), ('取消杯子的單', '第 2 張先做'), ('取消杯子的單', '第 2 張做到哪了'), ('杯子那張先做', '第 4 張取消'), ('把單子改送貨架', '第 2 張取消'), ('取消杯子的單', '還有幾張沒做'), ('取消杯子的單', '第 3 張'), ('杯子那張先做', '第 3 張取消'),
    ('杯子送門口還是貨架', '瓶子送包裝區'), ('杯子送門口還是貨架', '第 2 張取消'), ('送幾個瓶子到門口', '杯子送兩個到貨架'), ('我要一個杯子', '瓶子送門口'), ('我要一個杯子', '車子去門口'),
    ('把東西送到貨架', '車子在哪裡'), ('把東西送到貨架', '瓶子送門口'), ('把東西送到貨架', '取消瓶子那張')])
def test_something_else_is_a_new_sentence(desk, sentence, new):
    desk.hear(sentence, by='林')
    desk.hear(new, by='林')
    assert desk.session.task == new


@pytest.mark.parametrize('sentence', ['取消杯子的單', '杯子那張先做', '杯子送門口還是貨架', '送幾個瓶子到門口', '我要一個杯子', '把東西送到貨架'])
@pytest.mark.parametrize('no', ['算了', '不用了', '算了，不用了', '沒事', 'never mind'])
def test_never_mind(desk, sentence, no):
    desk.hear(sentence, by='林')
    assert desk.hear(no, by='林') == followup.LEFT_IT
    assert len(desk.book.all()) == 4 and not desk.book.all(CANCELLED) and not desk.asked


def test_neither_of_them(desk):
    """「都不要」 to 「要先做哪一張？」 must not cancel all orders"""
    desk.hear('杯子那張先做', by='林')
    assert desk.hear('都不要', by='林') == followup.LEFT_IT and not desk.book.all(CANCELLED)


def test_only_the_one_who_was_asked_and_not_much_later(desk, monkeypatch):
    desk.hear('取消杯子的單', by='林')
    desk.hear('第 2 張', by='王')
    assert desk.session.task == '第 2 張'
    now = followup.time.monotonic()
    monkeypatch.setattr(followup, 'time', type('T', (), {'monotonic': staticmethod(lambda: now + followup.SECONDS + 5)}))
    desk.hear('第 2 張', by='林')
    assert desk.session.task == '第 2 張'


def test_only_the_last_question(desk):
    desk.hear('取消杯子的單', by='林')
    desk.hear('還有幾張沒做', by='林')
    desk.hear('第 2 張', by='林')
    assert desk.session.task == '第 2 張' and not desk.book.all(CANCELLED)


def test_asked_again_when_it_is_still_not_clear(desk):
    desk.hear('取消杯子的單', by='林')
    assert '要取消哪一張' in desk.hear('杯子那張取消', by='林') and not desk.book.all(CANCELLED)
    desk.hear('門口那張', by='林')
    assert desk.session.task == '第 2 張取消'


# ---------- the desk has read back what it wrote down
@pytest.fixture
def told(shop):
    """told(sentence, [(thing, place) ...]): the sentence has been written down as these orders, and the desk has read them back"""
    shop.order(('bottle', 'shelf'))
    shop.book.start(1)

    def told(sentence, *pairs):
        steps = [call('deliver', object=t, place={'door': '門口', 'shelf': '貨架', 'packing': '包裝區'}[p]) for t, p in pairs]
        d = desk_module.Desk(shop.foreman, lambda: ScriptedModel([*steps, *[Message('assistant', '好')] * 20]), wait=True)
        assert d.hear(sentence, by='林').startswith('收到')
        return d
    return told


@pytest.mark.parametrize('sentence, pairs, answer, becomes', [
    ('杯子送門口', [('cup', 'door')], '不對，是貨架', '第 2 張改送貨架'), ('杯子送門口', [('cup', 'door')], '不是，是包裝區', '第 2 張改送包裝區'), ('杯子送門口', [('cup', 'door')], '錯了，是瓶子', '第 2 張改成瓶子'),
    ('杯子送門口', [('cup', 'door')], '我是說貨架', '第 2 張改送貨架'), ('杯子送門口', [('cup', 'door')], '不對不對，應該是送到貨架', '第 2 張改送貨架'), ('杯子送門口', [('cup', 'door')], '啊，說錯了，要瓶子', '第 2 張改成瓶子'),
    ('杯子送門口', [('cup', 'door')], '不對，瓶子送貨架', '第 2 張取消改送瓶子到貨架'), ('杯子送門口', [('cup', 'door')], '不是門口，是貨架', '第 2 張改送貨架'), ('杯子送門口', [('cup', 'door')], '不是杯子，是瓶子', '第 2 張改成瓶子'),
    ('杯子送門口，瓶子送貨架', [('cup', 'door'), ('bottle', 'shelf')], '不對，瓶子送包裝區', '第 3 張改送包裝區'), ('杯子送門口，瓶子送貨架', [('cup', 'door'), ('bottle', 'shelf')], '不對，送門口的是瓶子', '第 2 張改成瓶子'),
    ('杯子送門口', [('cup', 'door')], '算了，不要了', '第 2 張取消'), ('杯子送門口', [('cup', 'door')], '取消', '第 2 張取消'), ('杯子送門口，瓶子送貨架', [('cup', 'door'), ('bottle', 'shelf')], '都不要了', '第 2、3 張取消'),
    ('送一個杯子到門口', [('cup', 'door')], '不對，要三個', '再送 2 個杯子到門口'), ('兩個杯子送門口', [('cup', 'door')], '不對，一個就好', '第 3 張取消')])
def test_no_that_is_wrong(told, sentence, pairs, answer, becomes):
    d = told(sentence, *pairs)
    d.hear(answer, by='林')
    assert d.session.task == becomes


@pytest.mark.parametrize('new', ['瓶子送貨架', '第 1 張做到哪了', '謝謝', '好', '對', '還有幾張', '車子去門口', '不對嗎？', '不是貨架嗎？', '杯子再送一個', '不對，第 1 張先做'])
def test_this_corrects_nothing(told, new):
    d = told('杯子送門口', ('cup', 'door'))
    d.hear(new, by='林')
    assert d.session.task == new


def test_wrong_but_what(told, shop):
    """「不對」 alone: nothing is changed, the desk asks, and the next answer still counts"""
    d = told('杯子送門口', ('cup', 'door'))
    assert d.hear('不對', by='林') == followup.WHAT_IS_WRONG and [o.state for o in shop.book.all()][1:] == [WAITING]
    d.hear('貨架', by='林')
    assert d.session.task == '第 2 張改送貨架'


def test_two_and_it_is_not_clear_which(told, shop):
    d = told('杯子送門口，瓶子送貨架', ('cup', 'door'), ('bottle', 'shelf'))
    assert '要改哪一張' in d.hear('不對，是包裝區', by='林') and CANCELLED not in [o.state for o in shop.book.all()]
    d.hear('第 3 張', by='林')
    assert d.session.task == '第 3 張改送包裝區'


def test_what_has_begun_is_not_corrected_quietly(told, shop):
    """Meanwhile the foreman has started it: the same rules as for every other order that is being done"""
    d = told('杯子送門口', ('cup', 'door'))
    shop.book.arrived(1), shop.book.done(1, '有人拿走了'), shop.book.start(2)
    assert '正在做，要改請先說「停」' in d.hear('不對，是貨架', by='林')


def test_simplified_characters(shop):
    """Some keyboards and speech programs write them"""
    d = desk_module.Desk(shop.foreman, lambda: ScriptedModel([call('deliver', object='瓶子', place='貨架'), Message('assistant', '好')]), wait=True)
    assert '瓶子 → 貨架' in d.hear('麻烦把两个瓶子送到货架，谢谢', by='林') and d.session.task == '麻煩把兩個瓶子送到貨架，謝謝'
    assert d.hear('车子停下来', by='林').startswith('全部停下了')


def test_the_whole_way(shop):
    """It is carried out, and the book keeps both sentences"""
    shop.order(('bottle', 'shelf'), ('cup', 'door'), ('cup', 'packing'))
    shop.book.start(1)
    steps = [Message('assistant', '要哪一張？'), call('cancel_order', number=3), Message('assistant', '好'), call('deliver', object='bottle', place='門口'), Message('assistant', '好')]
    d = desk_module.Desk(shop.foreman, lambda: ScriptedModel(steps), wait=True)
    assert '要取消哪一張' in d.hear('取消杯子的單', by='林')
    assert d.hear('第 3 張', by='林').startswith('取消了 1 張：第 3 張')
    assert [o.state for o in shop.book.all()][1:] == [WAITING, CANCELLED]
    assert '要哪一個' in d.hear('瓶子送門口還是貨架', by='林')
    assert '收到 1 張：第 4 張 瓶子 → 門口' in d.hear('門口', by='林')
    assert shop.book[4].said == '瓶子送門口還是貨架（門口）'


def test_yes_to_what_the_model_has_understood(shop, monkeypatch):
    """No rule reads the sentence, the desk offers what the model wanted, and the person says 「對」"""
    nothing, read = desk_module.wishes.read('你好', ()), desk_module.wishes.read
    monkeypatch.setattr(desk_module.wishes, 'read', lambda task, places: nothing if '嘰哩' in task else read(task, places))
    wants = call('deliver', object='bottle', place='貨架')
    d = desk_module.Desk(shop.foreman, lambda: ScriptedModel([wants, Message('assistant', '好'), wants, Message('assistant', '好')]), wait=True)
    answer = d.hear('嘰哩瓶子咕嚕貨架', by='林')
    assert '「瓶子送到貨架」' in answer and '「對」' in answer and not shop.book.all()
    assert '收到 1 張' in d.hear('對', by='林') and [(o.thing, o.place) for o in shop.book.all()] == [('bottle', 'shelf')]


@pytest.mark.parametrize('yes', ['對', '是的', '對啊', '沒錯', '好', '嗯', '對對對', '對，就是這樣', 'yes', 'OK'])
def test_ways_to_say_yes(yes):
    assert followup.offered('瓶子送到貨架')(yes) == '瓶子送到貨架'


@pytest.mark.parametrize('no', ['不是', '不對', '對不起', '好像不是', '是瓶子送門口', '對了，杯子也送'])
def test_this_is_no_yes(no):
    assert followup.offered('瓶子送到貨架')(no) is None
