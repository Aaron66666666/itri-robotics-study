"""From a sentence to orders in the book. The model is a script here; what the real one does is measured by eval_desk.py"""
import queue
import sys
import threading
import time

import pytest

from book import ASK, CANCELLED, DONE, RUNNING, WAITING
import desk as desk_module
from robot_agent.llm import ScriptedModel
from robot_agent.messages import Message, ToolCall
import wishes


def call(name, **arguments):
    return Message('assistant', '', [ToolCall('1', name, arguments)])


def final(text='好'):
    return Message('assistant', text)


@pytest.fixture
def say(shop):
    def say(text, *steps):
        say.model = ScriptedModel(list(steps))
        return desk_module.Desk(shop.foreman, lambda: say.model, wait=True).hear(text, by='林')
    return say


@pytest.mark.parametrize('stop', ['停', '别动', '快stop', '危险'])
def test_a_typed_stop_does_not_wait_for_the_model(shop, stop):
    thinks, ends = threading.Event(), threading.Event()

    class Slow:
        name = 'slow'

        def chat(self, messages, tools):
            thinks.set()
            ends.wait(5)
            return final('好')
    desk = desk_module.Desk(shop.foreman, Slow, say=lambda s: None, wait=True)
    desk.type('杯子送門口\n', '林')
    assert thinks.wait(2)
    desk.type(f'{stop}\n', '林')
    halted = shop.cell.halted
    ends.set()
    assert halted


@pytest.mark.parametrize('stop', ['停', '别动', '快stop'])
def test_a_typed_stop_does_not_wait_for_the_arm(shop, stop):
    """看過了 moves the arm for some seconds, and 停 may be typed in that time"""
    desk, moves, ends = desk_module.Desk(shop.foreman, None, say=lambda s: None), threading.Event(), threading.Event()
    shop.cell.looked_at = lambda: (moves.set(), ends.wait(5))
    threading.Thread(target=lambda: [desk.type(text, '林') for text in ('看過了\n', f'{stop}\n')], daemon=True).start()
    assert moves.wait(2)
    end = time.monotonic() + 1
    while not shop.cell.halted and time.monotonic() < end:
        time.sleep(0.01)
    heard = shop.cell.halted
    ends.set()
    assert heard


@pytest.fixture
def others_write(shop):
    """The timetable, other programs and the page put orders into the book all the time"""
    over, usual = threading.Event(), sys.getswitchinterval()

    def write():
        while not over.is_set():
            with shop.book._changed:                # as book.order() does
                shop.book.orders[99] = shop.book.orders[1]
            time.sleep(0)                           # now it is somebody else's turn
            with shop.book._changed:
                del shop.book.orders[99]
            time.sleep(0)
    shop.foreman.stop()
    shop.order(*[('cup', 'door')] * 30)
    sys.setswitchinterval(1e-6)                 # the threads take turns as often as possible
    writer = threading.Thread(target=write)
    writer.start()
    yield
    over.set()
    writer.join()
    sys.setswitchinterval(usual)


@pytest.mark.parametrize('ask', ['session', 'overview', 'needs', 'go_on'])
def test_reading_while_others_write(shop, others_write, ask):
    s, end = desk_module.DeskSession(shop.foreman, '你好', '林', 'chat') if ask == 'overview' else None, time.monotonic() + 0.5
    while time.monotonic() < end:
        if ask == 'session':
            desk_module.DeskSession(shop.foreman, '剛剛那張再做一次', '林', 'chat')
        elif ask == 'overview':
            desk_module.overview(s)
        elif ask == 'needs':
            shop.foreman.needs()
        else:
            shop.foreman.stop()
            shop.foreman.go_on()


# ---------- nets for sentences no rule understands: nothing happens without a word
@pytest.fixture
def no_rules(monkeypatch):
    """A sentence that the rules cannot read at all, whatever they learn later"""
    nothing = desk_module.wishes.read('你好', ())
    monkeypatch.setattr(desk_module.wishes, 'read', lambda *_: nothing)


def test_what_only_the_model_has_understood_is_asked_about(shop, say, no_rules):
    answer = say('瓶子放過去貨架那邊擺', call('deliver', object='bottle', place='貨架'), final('瓶子還在原地，貨架空著。'))
    assert not shop.book.orders and '「瓶子送到貨架」' in answer and '沒有' in answer and '還在原地' not in answer


def test_the_model_wants_to_cancel_and_nobody_knows_why(three, say):
    answer = say('唉那個就這樣吧', call('cancel_order', number=3), call('do_first', number=4), call('cancel_order', number=99), final('好'))
    assert CANCELLED not in three.states() and '取消第 3 張' in answer and '第 4 張先做' in answer and '99' not in answer and '沒有' in answer


def test_no_question_about_it_when_something_was_done(shop, say):
    answer = say('杯子送到門口', call('deliver', object='bottle', place='貨架'), call('deliver', object='cup', place='門口'), final())
    assert orders(shop) == [('deliver', 'cup', 'door')] and '貨架' not in answer


def test_a_new_one_like_one_that_waits(three, say):
    """Perhaps the sentence was about the old one"""
    answer = say('最急的是杯子送到門口', call('deliver', object='cup', place='門口'), final())
    assert orders(three)[4:] == [('deliver', 'cup', 'door')] and '第 2 張也是' in answer
    answer = say('兩個瓶子送到門口', call('deliver', object='bottle', place='門口'), call('deliver', object='bottle', place='門口'), final())
    assert len(orders(three)) == 7 and '也是' not in answer


@pytest.mark.parametrize('text, first, then', [
    ('瓶子先去貨架再去門口', call('go_to', place='門口'), call('deliver', object='bottle', place='貨架')), ('先去充電站，再把杯子送到門口', call('deliver', object='cup', place='門口'), call('go_to', place='充電站'))])
def test_a_drive_and_a_delivery_in_the_order_of_the_sentence(shop, say, text, first, then):
    say(text, first, then, first, final())
    assert [o[0] for o in orders(shop)] == (['deliver', 'go'] if '瓶子' in text else ['go', 'deliver'])


@pytest.mark.parametrize('text', [
    '好了可以繼續', '可以了，繼續吧', '沒事了，繼續', 'OK 繼續', '好，繼續做', '繼續動吧', '繼續！', '繼續做剩下的單子。', '繼續做後面的單子', '繼續之前的工作！', '繼續做接下來的命令', '繼續執行接下來的任務',
    '要把今天的單子繼續做下去', '繼續做吧，順著單子來', '接著做剩下的', '請繼續執行', '恢復工作', '把剩下的做完', '繼續！快一點', '我看過了，繼續', '今天的單子繼續做', '剩下的繼續'])
def test_going_on_in_other_words(shop, say, text):
    shop.foreman.stop('林')
    assert '繼續做' in say(text) and not shop.cell.halted


@pytest.mark.parametrize('text', ['繼續，但第 2 張不要做', '繼續，第 2 張先做', '繼續做下去，杯子還不足', '繼續，等我走開', '明天再繼續', '可以繼續了嗎', '先不要繼續', '繼續送瓶子', '繼續，但別再等了', '為什麼不繼續'])
def test_going_on_was_not_all_they_said(three, say, text):
    """Nothing moves as long as it is not clear, and they read that everything still stands"""
    three.foreman.stop('林')
    answer = say(text, *[final('好')] * 5)
    assert three.cell.halted and '停住的' in answer and '「繼續」' in answer


@pytest.mark.parametrize('text', ['繼續剛剛的', '好，沒事了，繼續送貨', '繼續下去就好', '都撿起來了，繼續', '人走了，繼續', '繼續喔，謝謝', '檢查好了，可以繼續動了', '沒問題，請你們接著做'])
def test_all_is_clear(shop, say, text):
    shop.foreman.stop('林')
    assert '繼續做' in say(text) and not shop.cell.halted


@pytest.mark.parametrize('text', ['我的手還在裡面，繼續', '有人在裡面，繼續', '還沒好，繼續', '卡住了，繼續', '撞到了，繼續', '繼續，走開', '繼續，小心', '手臂壞了，繼續'])
def test_not_while_something_is_wrong(three, say, text):
    """Moving is the one thing that must never come from a guess"""
    three.foreman.stop('林')
    assert three.cell.halted and '「繼續」' in say(text, *[final('好')] * 5) and three.cell.halted


@pytest.mark.parametrize('text', ['重新開始', '動起來', '車子可以走了', '好，走吧', '沒事，可以動了', '現在怎麼樣了', '第 3 張取消'])
def test_every_answer_says_that_it_has_stopped(three, say, text):
    three.foreman.stop('林')
    answer = say(text, *[final('好')] * 5)
    assert three.cell.halted and '停住' in answer and '說「繼續」' in answer and '好現在' not in answer


@pytest.mark.parametrize('unit', ['好', '謝', '謝謝', '剩下的', '繼續', '了', '，', '可以', '你們', '把', '看過了，'])
def test_no_odd_sentence_keeps_it_busy(shop, unit):
    """Somebody leans on the keyboard. While Python compares words it does nothing else, so 停 would wait as well"""
    start = time.monotonic()
    for end in ('', 'x', '，繼續', 'x，繼續'):
        desk_module.goes_on((unit * 300)[:300] + end, shop.cell.site.places)
    assert time.monotonic() - start < 2


def test_too_long_a_sentence(shop, say):
    answer = say('杯子送門口，' * 60)
    assert '太長' in answer and '分開說' in answer and not shop.book.orders and not say.model.calls
    assert '全部停下了' in say('啊' * 400 + '，停！') and shop.cell.halted


def test_going_on_when_nothing_has_stopped(shop, say):
    assert '沒有停住' in say('繼續做剩下的單子') and not shop.cell.halted


@pytest.mark.parametrize('text', ['不要繼續', '等一下再繼續', '可以繼續了嗎', '可以繼續？', '先不要繼續', '繼續送杯子到門口', '什麼時候繼續'])
def test_not_going_on(shop, say, text):
    shop.foreman.stop('林')
    say(text, final('好'), final('好'), final('好'), final('好'))
    assert shop.cell.halted


def test_who_wants_to_be_called(shop, say):
    answer = say('瓶子送門口，送到了叫我', call('deliver', object='bottle', place='門口'), final())
    assert orders(shop) == [('deliver', 'bottle', 'door')] and '叫我' in answer and '網頁' in answer


def test_an_order_that_goes_to_the_door_is_not_taken_from_there(three, say):
    answer = say('去門口的杯子改去貨架', call('deliver', object='cup', place='貨架'), final())
    assert three.states() == [RUNNING, CANCELLED, WAITING, WAITING, WAITING] and '沒有手臂' not in answer and '換成這張' in answer


@pytest.mark.parametrize('text', ['我再確認一次要送杯子到門口', '我們主管要送杯子到門口', '麻煩機器人送一個杯子到門口'])
def test_who_brings_it_is_not_what_is_brought(shop, say, text):
    assert '不會拿' not in say(text, call('deliver', object='cup', place='門口'), final()) and orders(shop) == [('deliver', 'cup', 'door')]


def test_once_more_what_was_cancelled(three, say):
    answer = say('再做一次之前取消的單', call('deliver', object='cup', place='貨架'), final())
    assert len(orders(three)) == 4 and '沒有' in answer
    three.foreman.cancel(3)
    say('再做一次之前取消的單', call('deliver', object='bottle', place='包裝區'), final())
    assert orders(three)[4:] == [('deliver', 'bottle', 'packing')]


def test_the_later_ones_first(three, say):
    """All of them before the next one? That is hardly meant"""
    answer = say('這張單子先做後面的吧', *[call('do_first', number=n) for n in (4, 3)], final())
    assert '要先做哪一張' in answer and not any(o.front for o in three.book.orders.values())


def test_the_name_of_a_person_is_understood(shop, say):
    shop.foreman.order('cup', 'door', by='早班'), shop.foreman.order('bottle', 'shelf', by='林'), shop.foreman.order('bottle', 'door', by='早班')
    answer = say('早班的單還有幾張', final())
    assert '第 1 張' in answer and '第 3 張' in answer and '第 2 張' not in answer
    answer = say('早班的單全部不要', call('cancel_order', number=1), call('cancel_order', number=3), final())
    assert shop.states() == [CANCELLED, WAITING, CANCELLED] and '沒有照做' not in answer


def test_how_far_are_you(three, say):
    answer = say('目前進行到哪', final())
    assert '清單上沒有' not in answer and '第 1 張' in answer


def orders(shop):
    return [(o.what, o.thing, o.place) for o in shop.book.orders.values()]


def test_one_sentence_two_orders(shop, say):
    answer = say('杯子送門口，瓶子送包裝區', call('deliver', object='杯子', place='門口'), call('deliver', object='bottle', place='包裝區'), final())
    assert orders(shop) == [('deliver', 'cup', 'door'), ('deliver', 'bottle', 'packing')]
    assert '2 張' in answer and '杯子 → 門口' in answer and '瓶子 → 包裝區' in answer
    o = shop.book[1]
    assert (o.by, o.via, o.said) == ('林', 'chat', '杯子送門口，瓶子送包裝區')
    assert not shop.cell.arm.moves and not shop.cell.vehicle.trips          # the desk moves nothing


def test_the_model_forgets_half_of_it(shop, say):
    answer = say('杯子送門口，瓶子送包裝區', call('deliver', object='杯子', place='門口'), final('已經送到門口了'),
                 call('deliver', object='瓶子', place='包裝區'), final('都送到了'))
    assert orders(shop) == [('deliver', 'cup', 'door'), ('deliver', 'bottle', 'packing')] and '送到了' not in answer
    asked = say.model.calls[2][-1]
    assert asked.role == 'user' and '瓶子' in asked.content and '包裝區' in asked.content


def test_the_model_never_gets_it(shop, say):
    answer = say('杯子送門口，瓶子送包裝區', call('deliver', object='杯子', place='門口'), *[final()] * 6)
    assert orders(shop) == [('deliver', 'cup', 'door')] and '沒有下單' in answer and '瓶子 → 包裝區' in answer


def test_what_was_not_asked_for_is_not_written_down(shop, say):
    answer = say('杯子送門口', call('deliver', object='瓶子', place='門口'), call('deliver', object='杯子', place='貨架'), call('go_to', place='貨架'),
                 call('deliver', object='杯子', place='門口'), call('deliver', object='杯子', place='門口'), final())
    assert orders(shop) == [('deliver', 'cup', 'door')] and '1 張' in answer


def test_a_place_and_a_thing_that_nobody_knows(shop, say):
    answer = say('杯子拿去二樓，瓶子拿去門口', call('deliver', object='杯子', place='二樓'), call('deliver', object='杯子', place='門口'),
                 call('deliver', object='瓶子', place='門口'), final())
    assert orders(shop) == [('deliver', 'bottle', 'door')] and '二樓' in answer and '沒有下單' in answer and '瓶子 → 門口' in answer
    answer = say('把椅子跟杯子送到門口', call('deliver', object='椅子', place='門口'), call('deliver', object='杯子', place='門口'), final())
    assert orders(shop)[1:] == [('deliver', 'cup', 'door')] and '椅子' in answer


@pytest.mark.parametrize('text', ['瓶子送到門口了嗎？', '瓶子先不要送門口', '我把瓶子送到門口了'])
def test_no_order_for_a_question_or_a_remark(shop, say, text):
    say(text, call('deliver', object='瓶子', place='門口'), final('好'))
    assert not shop.book.orders


def test_urgent_and_several_of_one_kind(shop, say):
    shop.order(('bottle', 'shelf'), ('bottle', 'door'))
    shop.book.start(1)
    answer = say('馬上送兩個杯子到門口', call('deliver', object='杯子', place='門口'), final())
    assert orders(shop)[2:] == [('deliver', 'cup', 'door')] * 2 and all(shop.book[i].urgent for i in (3, 4))
    assert [o.id for o in shop.book.waiting()] == [3, 4, 2] and '急件' in answer and '2 張' in answer


def test_deliver_and_then_drive(shop, say):
    say('瓶子送包裝區，然後車子去門口', call('deliver', object='瓶子', place='包裝區'), final(), call('go_to', place='門口'), final())
    assert orders(shop) == [('deliver', 'bottle', 'packing'), ('go', None, 'door')]


# ---- orders that are in the book
@pytest.fixture
def three(shop):
    shop.order(('bottle', 'shelf'), ('cup', 'door'), ('bottle', 'packing'), ('cup', 'packing'))
    shop.book.start(1)
    return shop


def test_cancel(three, say):
    answer = say('瓶子去包裝區那張取消', call('cancel_order', number=3), final())
    assert three.states() == [RUNNING, WAITING, CANCELLED, WAITING] and '第 3 張' in answer and '取消' in answer


def test_cancel_all_and_the_model_stops_after_one(three, say):
    answer = say('後面的都取消', call('cancel_order', number=2), final(), call('cancel_order', number=3), call('cancel_order', number=4), final())
    assert three.states() == [RUNNING] + [CANCELLED] * 3 and '3 張' in answer


def test_sent_back_as_long_as_something_gets_done(shop, say):
    """A model that does one of eight things and wants to finish, again and again"""
    shop.order(*[('cup', 'door')] * 9)
    shop.book.start(1)
    answer = say('後面的都取消', *[step for n in range(2, 10) for step in (call('cancel_order', number=n), final())])
    assert shop.states() == [RUNNING] + [CANCELLED] * 8 and '還沒有下單' not in answer


def test_not_sent_back_for_ever(shop, say):
    shop.order(*[('cup', 'door')] * 9)
    shop.book.start(1)
    answer = say('後面的都取消', call('cancel_order', number=2), *[final()] * 40)
    assert shop.states() == [RUNNING, CANCELLED] + [WAITING] * 7 and '還沒有下單' in answer and len(say.model.calls) < 10


def test_cancel_the_wrong_one(three, say):
    say('第 3 張取消', call('cancel_order', number=2), call('cancel_order', number=3), final())
    assert three.states() == [RUNNING, WAITING, CANCELLED, WAITING]


def test_which_one(three, say):
    answer = say('杯子那張取消', call('cancel_order', number=2), final())
    assert three.states() == [RUNNING, WAITING, WAITING, WAITING] and '第 2 張' in answer and '第 4 張' in answer and '哪一張' in answer


def test_the_one_being_done_cannot_just_be_cancelled(three, say):
    answer = say('第 1 張取消', call('cancel_order', number=1), final())
    assert three.states()[0] == RUNNING and '正在做' in answer and '停' in answer


def test_nothing_to_cancel(shop, say):
    assert '沒有' in say('第 7 張取消', call('cancel_order', number=7), final())


@pytest.mark.parametrize('text', ['這系統能送杯子和瓶子嗎？', '這系統還可以送進包裝區嗎？', '機器人會送瓶子嗎', '手臂能拿杯子嗎？'])
def test_what_it_can_do(three, say, text):
    answer = say(text, call('list_orders'), final())
    assert '車子可以去' in answer and '杯子或瓶子' in answer and '還沒開始' not in answer and '不會拿' not in answer and len(orders(three)) == 4


@pytest.mark.parametrize('text', ['機器人幾點會到？', '手臂為什麼不會動？', '它今天可以做完嗎？', '機器人可以快一點嗎？', '它什麼時候會到門口？', '機器人接下來會做哪一張？'])
def test_when_and_why_are_about_the_orders(three, say, text):
    answer = say(text, call('list_orders'), final())
    assert '張（' in answer and '車子可以去' not in answer and len(orders(three)) == 4 and not three.cell.halted


@pytest.mark.parametrize('text', ['杯子裡有水嗎？', '瓶子是誰的', '這些東西很重嗎'])
def test_a_question_about_something_else(three, say, text):
    assert say(text, call('list_orders'), final()).startswith('我只知道單子的狀況')


@pytest.mark.parametrize('text', ['機器人等一下會先做哪一張？', '先做哪一張比較好？'])
def test_which_one_comes_first(three, say, text):
    answer = say(text, call('list_orders'), final())
    assert '正在做第 1 張' in answer and '要先做哪一張' not in answer and not any(o.front for o in three.book.orders.values())


def test_a_question_nobody_can_answer(three, say):
    answer = say('系統會記錄是誰下的單嗎？', final('會'))
    assert answer.startswith('這個我不知道') and '不會做' not in answer


def test_it_is_asked_where_when_the_model_has_done_nothing(shop, say):
    assert '瓶子要送到哪裡' in say('我去貨架的時候順便送一個瓶子過去', final('好')) and not shop.book.orders
    assert '杯子要送到哪裡' in say('車子到門口了，送一個杯子', final('好')) and not shop.book.orders


def test_it_is_asked_for_an_answer_and_not_for_a_call(three, say):
    assert '告訴我' not in say('還有哪些沒做，可以告訴我嗎？', call('list_orders'), final())


def test_not_now(shop, say):
    """「瓶子先不要送」 without such an order: nothing to cancel, and the user wants to read that it will not be sent"""
    answer = say('瓶子先不要送，等我通知', call('cancel_order', number=1), final())
    assert answer == '沒有在等的瓶子的單，不會送。'
    shop.order(('cup', 'door'))
    assert say('第 5 張取消', call('cancel_order', number=5), final()).startswith('沒有第 5 張單在等。還有 1 張沒做完')


def test_cancel_all_the_others(three, say):
    answer = say('除了第 3 張，其他都取消', call('stop'), call('cancel_order', number=3), call('cancel_order', number=2), call('cancel_order', number=4), final())
    assert three.states() == [RUNNING, CANCELLED, WAITING, CANCELLED] and not three.cell.halted and '第 3 張' not in answer
    assert '第 1 張' in answer and '「停」' in answer          # this one is being done, and goes on


@pytest.mark.parametrize('text, cancelled, new', [
    ('第 3 張取消，杯子送貨架', 3, ('deliver', 'cup', 'shelf')), ('瓶子那張取消，杯子送貨架', 3, ('deliver', 'cup', 'shelf')), ('杯子送貨架，包裝區那張瓶子不要了', 3, ('deliver', 'cup', 'shelf')),
    ('杯子不要送門口，送貨架', 2, ('deliver', 'cup', 'shelf'))])
def test_cancel_one_and_give_another(three, say, text, cancelled, new):
    """Whatever the model forgets, it is told"""
    answer = say(text, final('好'), call('cancel_order', number=cancelled), final('好'), call('deliver', object='杯子', place='貨架'), final('好'))
    assert three.book[cancelled].state == CANCELLED and orders(three)[4:] == [new] and len([o for o in three.states() if o == CANCELLED]) == 1
    assert f'第 {cancelled} 張' in answer and '杯子 → 貨架' in answer


def test_a_place_that_the_model_has_made_up(shop, say):
    """It sometimes translates a name or guesses one, and says it again and again. The sentence leaves only one place for this cup"""
    say('杯子送到包裝區', call('deliver', object='cup', place='packaging area'), final())
    assert orders(shop) == [('deliver', 'cup', 'packing')]
    say('車子開到門口', call('go_to', place='front_area'), final())
    say('杯子送到包裝區', call('deliver', object='mug', place='包裝區'), final())
    assert orders(shop)[1:] == [('go', None, 'door'), ('deliver', 'cup', 'packing')]


def test_made_up_and_more_than_one_fits(shop, say):
    """Two places are left for the cup: the model is told which, and has to say it"""
    say('杯子送到包裝區和門口', call('deliver', object='cup', place='packaging area'), call('deliver', object='cup', place='包裝區'), call('deliver', object='cup', place='front'), final())
    told = say.model.calls[1][-1].content
    assert "no place 'packaging area'" in told and '杯子 to 包裝區' in told and orders(shop) == [('deliver', 'cup', 'packing'), ('deliver', 'cup', 'door')]


@pytest.mark.parametrize('words', ['過去', '過來', '回去', '出去', '上去', '那邊'])
def test_a_word_that_is_no_place(shop, say, words):
    """The model takes it for a name. The person has not named a place: ask for one, and understand the answer"""
    answer = say(f'瓶子要送{words}', call('deliver', object='bottle', place=words), final())
    assert '瓶子要送到哪裡？' in answer and f'沒有{words}' not in answer and not orders(shop)


def test_a_place_that_the_user_has_made_up(shop, say):
    """There the model must not take another one"""
    answer = say('杯子送到會議室', call('deliver', object='cup', place='會議室'), final())
    assert 'the user asked for:' not in say.model.calls[1][-1].content and not shop.book.orders and '會議室' in answer


@pytest.mark.parametrize('sentence, written', [
    ('送cup到door', [('cup', 'door')]), ('把bottle拿到門口', [('bottle', 'door')]), ('幫我把cup送到shelf謝謝', [('cup', 'shelf')]), ('bottle跟cup都送到shelf', [('bottle', 'shelf'), ('cup', 'shelf')]),
    ('急！bottle到packing area', [('bottle', 'packing')]), ('杯子送到shelf', [('cup', 'shelf')])])
def test_english_words_without_spaces(shop, say, sentence, written):
    """「送cup到door」: many people in the technical professions write like that"""
    answer = say(sentence, *[call('deliver', object=t, place=p) for t, p in written], final())
    assert orders(shop) == [('deliver', t, p) for t, p in written] and '沒有' not in answer and '不會' not in answer


def test_the_model_names_nothing(shop, say):
    """An empty name is no thing that the arm cannot handle"""
    assert '不會拿，' not in say('杯子送門口', call('deliver', object='', place='門口'), call('deliver', object='cup', place='門口'), final()) and orders(shop) == [('deliver', 'cup', 'door')]


def test_a_mistake_in_the_program(shop, monkeypatch):
    """Whatever goes wrong with one sentence: it says so, and the next sentence is still heard, also from the keyboard"""
    said, d = queue.Queue(), None
    d = desk_module.Desk(shop.foreman, lambda: ScriptedModel([call('deliver', object='cup', place='門口'), final()]), say=said.put, wait=True)
    with monkeypatch.context() as m:
        m.setattr(wishes, 'settled', lambda *_: 1 / 0)
        d.type('杯子送貨架', '林')
        assert '出錯' in said.get(timeout=3) and not shop.book.all()
    d.type('杯子送門口', '林')
    assert '收到 1 張' in said.get(timeout=3) and orders(shop) == [('deliver', 'cup', 'door')]


def test_an_english_cancel(shop, say):
    shop.order(('cup', 'door'), ('bottle', 'shelf'))
    assert '取消了 1 張：第 2 張' in say('第2張cancel', call('cancel_order', number=2), final()) and shop.states() == ['waiting', 'cancelled']


def test_one_place_is_there_and_the_other_is_not(shop, say):
    answer = say('杯子送到門口和會議室', call('deliver', object='cup', place='會議室'), call('deliver', object='cup', place='門口'), final())
    assert orders(shop) == [('deliver', 'cup', 'door')] and '清單上沒有會議室' in answer


def test_not_there_but_here_is_an_order(shop, say):
    answer = say('杯子不要送門口，送貨架', final('杯子不送門口'), call('deliver', object='杯子', place='貨架'), final('好'))
    assert orders(shop) == [('deliver', 'cup', 'shelf')] and '杯子 → 貨架' in answer and '沒有' not in answer


def test_one_is_written_down_and_the_other_is_asked_about(three, say):
    answer = say('杯子那張取消，瓶子送門口', call('cancel_order', number=2), call('deliver', object='瓶子', place='門口'), final())
    assert orders(three)[4:] == [('deliver', 'bottle', 'door')] and CANCELLED not in three.states() and '哪一張' in answer and '瓶子 → 門口' in answer


def test_cancel_one_and_put_another_first(three, say):
    answer = say('第 3 張取消，第 4 張先做', call('cancel_order', number=3), final(), call('do_first', number=4), final())
    assert three.states() == [RUNNING, WAITING, CANCELLED, WAITING] and [o.id for o in three.book.waiting()] == [4, 2]
    assert '取消了 1 張：第 3 張' in answer and '第 4 張' in answer and '最前面' in answer


def test_the_first_one_named_is_the_first_one_done(three, say):
    say('第 4 張和第 2 張先做', call('do_first', number=4), call('do_first', number=2), final())
    assert [o.id for o in three.book.waiting()] == [4, 2, 3]


def test_a_range(three, say):
    answer = say('第二到第四張取消', call('cancel_order', number=2), call('cancel_order', number=4), final('取消了'), call('cancel_order', number=3), final())
    assert three.states() == [RUNNING] + [CANCELLED] * 3 and '3 張' in answer


def test_one_of_the_numbers_is_not_there(three, say):
    answer = say('第 3 張和第 9 張取消', call('cancel_order', number=3), call('cancel_order', number=9), final())
    assert three.states()[2] == CANCELLED and '沒有第 9 張單在等' in answer and answer.count('第 9 張') == 1


def test_only_to_the_very_front(three, say):
    answer = say('把第 4 張排到第 3 張前面', call('do_first', number=4), final())
    assert [o.id for o in three.book.waiting()] == [2, 3, 4] and '只能排到最前面' in answer


def test_was_it_cancelled(three, say):
    """A question, not a wish"""
    answer = say('第 3 張取消了嗎？', call('cancel_order', number=3), final('取消了'))
    assert CANCELLED not in three.states() and '第 3 張' in answer and '還沒開始' in answer


def test_cancel_but_not_which(three, say):
    answer = say('取消', call('cancel_order', number=2), final())
    assert three.states() == [RUNNING] + [WAITING] * 3 and '哪一張' in answer


def test_another_place(three, say):
    answer = say('杯子去門口那張改送貨架', call('deliver', object='杯子', place='貨架'), final())
    assert three.states() == [RUNNING, CANCELLED, WAITING, WAITING, WAITING] and orders(three)[4] == ('deliver', 'cup', 'shelf')
    assert '第 2 張' in answer and '杯子 → 貨架' in answer
    say('第 3 張改到門口', final(), call('deliver', object='瓶子', place='門口'), final())
    assert three.states()[2] == CANCELLED and orders(three)[5] == ('deliver', 'bottle', 'door')


def test_another_place_but_not_which(three, say):
    answer = say('杯子改送貨架', call('deliver', object='杯子', place='貨架'), final())
    assert len(three.book.orders) == 4 and '哪一張' in answer and '第 2 張' in answer and '第 4 張' in answer


def test_another_place_for_the_one_being_done(three, say):
    answer = say('第 1 張改送門口', call('deliver', object='瓶子', place='門口'), final())
    assert len(three.book.orders) == 4 and three.states()[0] == RUNNING and '正在做' in answer and '「停」' in answer


def test_another_place_without_such_an_order(shop, say):
    say('瓶子改送貨架', call('deliver', object='瓶子', place='貨架'), final())
    assert orders(shop) == [('deliver', 'bottle', 'shelf')]
    assert '第 9 張' in say('第 9 張改送門口', call('deliver', object='瓶子', place='門口'), final()) and len(shop.book.orders) == 1


def test_the_empty_vehicle_is_not_sent(shop, say):
    answer = say('把雨傘送到貨架', call('deliver', object='雨傘', place='貨架'), call('go_to', place='貨架'), final('車子到了貨架'))
    assert not shop.book.orders and '雨傘' in answer and '沒有下單' in answer
    answer = say('把那個送到門口', call('go_to', place='門口'), call('deliver', object='杯子', place='門口'), final('好了'))
    assert not shop.book.orders and '沒有下單' in answer and '杯子' in answer and '瓶子' in answer


@pytest.mark.parametrize('text, word', [('明天把瓶子送到門口', '明天'), ('貨架空了就補一個杯子', '就'), ('每天九點送一個杯子到包裝區', '每天')])
def test_only_now(shop, say, text, word):
    """Doing it at once would be wrong, so nothing is written down, and the user is told"""
    answer = say(text)
    assert not shop.book.orders and word in answer and '沒有下單' in answer and not say.model.calls


def test_the_model_is_not_pushed_when_the_user_has_not_decided(shop, say):
    answer = say('瓶子要不要送去門口，我考慮一下', call('list_places'), final('瓶子在桌上。'))
    assert not shop.book.orders and '沒有下單' in answer and len(say.model.calls) == 2


def test_a_time_in_a_question_or_about_an_order(three, say):
    assert '還有 4 張' in say('下午還有幾張單？', call('list_orders'), final())
    say('中午那張瓶子的取消', call('cancel_order', number=3), final())
    assert three.states()[2] == CANCELLED


def test_two_of_each(shop, say):
    say('杯子和瓶子各拿兩個去貨架', call('deliver', object='杯子', place='貨架'), call('deliver', object='瓶子', place='貨架'), final())
    assert sorted(orders(shop)) == [('deliver', 'bottle', 'shelf')] * 2 + [('deliver', 'cup', 'shelf')] * 2


def test_no_two_noes_in_one_sentence(shop, say):
    assert say('還有幾張單？', call('list_orders'), final()).startswith('現在沒有單子要做。')


def test_a_thing_with_an_english_name_is_told_once(shop, say):
    answer = say('把椅子和瓶子送到貨架', call('deliver', object='chair', place='貨架'), call('deliver', object='瓶子', place='貨架'), final())
    assert '不會拿椅子，' in answer and '你說的東西' not in answer
    assert '不會拿你說的東西，' in say('貨架要一個滑板', call('deliver', object='skateboard', place='貨架'), final())


def test_first(three, say):
    answer = say('第 4 張先做', call('do_first', number=4), final())
    assert [o.id for o in three.book.waiting()] == [4, 2, 3] and '第 4 張' in answer and '最前面' in answer


def test_cancel_what_was_not_mentioned(three, say):
    say('把杯子送到貨架', call('cancel_order', number=2), call('do_first', number=3), call('deliver', object='杯子', place='貨架'), final())
    assert three.states() == [RUNNING, WAITING, WAITING, WAITING, WAITING]


def test_questions_about_the_orders_are_answered_from_the_book(three, say):
    answer = say('還有幾張沒做？', final('沒有了'))                                  # the model is wrong
    assert '4 張' in answer and '第 1 張' in answer and '沒有了' not in answer
    answer = say('杯子送到門口了沒？', call('list_orders'), final('送到了'))
    assert '第 2 張' in answer and '還沒' in answer and '送到了' not in answer
    three.foreman.stop(by='林')
    assert '停住' in say('現在做到哪了？', final('好'))


def test_what_was_done_today(shop, say):
    shop.order(('bottle', 'shelf'), ('cup', 'door'))
    shop.work()
    assert '2 張' in say('今天做完幾張？', final('0 張')) and shop.states() == [DONE, DONE]
    assert '拿走' in say('杯子送到了嗎？', final('沒有'))


def test_about_one_order(three, say):
    answer = say('第 3 張做到哪了？', final('不知道'))
    assert answer.startswith('第 3 張（瓶子 → 包裝區）還沒開始，前面還有 2 張') and '第 2 張' not in answer
    assert '沒有第 12 張單' in say('第 12 張呢？', final('快了'))


def test_why_it_did_not_work(shop, say):
    shop.order(('bottle', 'door'), ('cup', 'shelf'))
    shop.book.start(1), shop.book.fail(1, '等了 60 秒沒有人拿')
    for text in ('第 1 張為什麼失敗了？', '哪幾張沒有做成？', '瓶子為什麼沒有送到？'):
        assert '等了 60 秒沒有人拿' in say(text, final('因為太重')), text
    shop.foreman.stop(by='林')
    assert '有人喊停' in say('為什麼停住了？', final('不知道'))


# ---- once more, and corrections
@pytest.fixture
def done(shop):
    shop.order(('bottle', 'shelf'), ('cup', 'door'), ('cup', 'packing'))
    shop.book.start(1), shop.book.arrived(1), shop.book.done(1, '有人拿走了'), shop.book.start(2), shop.book.fail(2, '車子沒有開到門口'), shop.book.cancel(3)
    return shop


@pytest.mark.parametrize('text, thing, place, n', [
    ('第 1 張再做一次', '瓶子', '貨架', 1), ('失敗的那張重做', '杯子', '門口', 1), ('瓶子再送一次', '瓶子', '貨架', 1), ('再送兩個瓶子', '瓶子', '貨架', 2), ('再送一個瓶子到門口', '瓶子', '門口', 1)])
def test_once_more(done, say, text, thing, place, n):
    """The model does not know what the old order was; code tells it"""
    answer = say(text, final('好'), call('deliver', object=thing, place=place), final())
    assert [(done.cell.zh(t), done.cell.place[p]) for _, t, p in orders(done)[3:]] == [(thing, place)] * n and f'{thing} → {place}' in answer


def test_nothing_to_do_once_more(shop, say):
    assert '沒有' in say('第 7 張再做一次', call('deliver', object='杯子', place='門口'), final('好')) and not shop.book.orders


def test_i_meant_another_place(three, say):
    answer = say('說錯了，是貨架不是包裝區', final('好'), call('deliver', object='杯子', place='貨架'), final())
    assert three.states()[:4] == [RUNNING, WAITING, WAITING, CANCELLED] and orders(three)[4:] == [('deliver', 'cup', 'shelf')] and '第 4 張' in answer


def test_i_meant_another_thing(three, say):
    answer = say('第 3 張改成杯子', final(), call('deliver', object='杯子', place='包裝區'), final())
    assert three.states()[2] == CANCELLED and orders(three)[4:] == [('deliver', 'cup', 'packing')] and '第 3 張' in answer
    assert '正在做' in say('不是瓶子，是杯子', final('好')) and len(three.book.orders) == 5          # the only bottle left is the first one


def test_nothing_to_correct(shop, say):
    assert '沒有' in say('說錯了，是貨架不是門口', final('已經改了')) and not shop.book.orders


# ---- how many
@pytest.mark.parametrize('text, word', [('送十二個杯子到門口', '十二個'), ('送幾個杯子去門口', '幾個'), ('杯子和瓶子送貨架，要三個', '三個')])
def test_how_many_is_asked_not_guessed(shop, say, text, word):
    answer = say(text)
    assert not shop.book.orders and word in answer and '沒有下單' in answer and not say.model.calls


def test_two_here_and_one_there(shop, say):
    say('杯子兩個送門口，一個送貨架', call('deliver', object='杯子', place='門口'), call('deliver', object='杯子', place='貨架'), final())
    assert orders(shop) == [('deliver', 'cup', 'door')] * 2 + [('deliver', 'cup', 'shelf')]


def test_what_stands_elsewhere_cannot_be_fetched(shop, say):
    answer = say('把貨架上的杯子拿到門口', call('deliver', object='杯子', place='門口'), final('好，馬上送'))
    assert not shop.book.orders and '貨架' in answer and '沒有手臂' in answer and '沒有下單' in answer


@pytest.mark.parametrize('text, claim', [
    ('第 2 張改成兩個', '好的，第 2 張已經改成兩個了。'), ('第 3 張晚點再做', '第 3 張會晚點再做。'), ('第 2 張和第 4 張對調', '已對調。'), ('不用管第 3 張', '好，第 3 張取消了。'),
    ('剛才說的不算', '好的，已經取消剛才的單子。'), ('當我沒說', '好，已刪除。'), ('把順序倒過來', '順序已經倒過來了。'), ('幫我安排一下', '我會安排杯子送到門口。')])
def test_it_never_says_done_when_nothing_was_done(three, say, text, claim):
    """The model says so; the book says otherwise"""
    before = three.states()
    answer = say(text, final(claim))
    assert three.states() == before and claim not in answer and '沒有' in answer, answer


@pytest.mark.parametrize('text, reply', [('你好', '你好！需要我幫忙嗎？'), ('謝謝', '不客氣！'), ('你是誰', '我是工頭。')])
def test_small_talk_stays(three, say, text, reply):
    assert say(text, final(reply)) == reply


def test_a_question_is_no_order(three, say):
    assert '充電站' in say('車子在哪裡？', final('車子已經在充電站了。'))


def test_the_one_being_done_by_other_words(three, say):
    answer = say('正在做的那張取消', call('cancel_order', number=1), final())
    assert CANCELLED not in three.states() and '第 1 張' in answer and '「停」' in answer and '第 2 張' not in answer


def test_taken_back_in_the_same_sentence(shop, say):
    answer = say('杯子送到門口，不對，是貨架', call('deliver', object='杯子', place='貨架'), final())
    assert orders(shop) == [('deliver', 'cup', 'shelf')] and '貨架' in answer and '門口' not in answer
    assert shop.book[1].said == '杯子送到門口，不對，是貨架'                        # the records keep what was really said
    answer = say('瓶子送到門口，不對，等我想想')
    assert len(shop.book.orders) == 1 and '沒有照做' in answer and not say.model.calls


def test_cancel_this_one_no_that_one(three, say):
    say('第 3 張取消，不對，第 4 張', call('cancel_order', number=3), call('cancel_order', number=4), final())
    assert three.states() == [RUNNING, WAITING, WAITING, CANCELLED]


def test_a_choice_is_left_to_the_person(shop, say):
    answer = say('杯子送到門口還是貨架好呢')
    assert not shop.book.orders and '門口還是貨架' in answer and '沒有下單' in answer and not say.model.calls


def test_one_of_two_is_enough(shop, say):
    answer = say('杯子或瓶子送一個到門口', call('deliver', object='瓶子', place='門口'), call('deliver', object='杯子', place='門口'), final())
    assert orders(shop) == [('deliver', 'bottle', 'door')] and '1 張' in answer and '杯子' not in answer


def test_what_it_cannot_do_is_said(shop, say):
    answer = say('把瓶子裝滿水再送到門口', call('deliver', object='瓶子', place='門口'), final())
    assert orders(shop) == [('deliver', 'bottle', 'door')] and '裝滿水' in answer and '不會' in answer
    answer = say('把瓶子丟掉', final('好的，已經丟掉了。'))
    assert len(shop.book.orders) == 1 and '丟掉' in answer and '不會' in answer and '已經' not in answer


def test_in_the_order_in_which_it_was_said(shop, say):
    """The model takes them as they come; the person has said what comes first"""
    say('瓶子送貨架，杯子先送門口', call('deliver', object='瓶子', place='貨架'), call('deliver', object='杯子', place='門口'), call('deliver', object='瓶子', place='貨架'), final())
    assert orders(shop) == [('deliver', 'cup', 'door'), ('deliver', 'bottle', 'shelf')]


def test_words_that_were_not_understood_are_named(three, say):
    assert '「橫著放」' in say('把瓶子橫著放送到門口', call('deliver', object='瓶子', place='門口'), final())
    assert '「' not in say('把瓶子送到門口，謝謝', call('deliver', object='瓶子', place='門口'), final())


def test_who_ordered_it(three, say):
    answer = say('第 3 張是誰下的？', call('list_orders'), final())
    assert '林' in answer and '第 3 張' in answer


def test_cancelled_and_replaced(three, say):
    answer = say('第 3 張取消改送瓶子到門口', call('cancel_order', number=3), call('deliver', object='瓶子', place='門口'), final())
    assert three.states()[:4] == [RUNNING, WAITING, CANCELLED, WAITING] and orders(three)[4:] == [('deliver', 'bottle', 'door')] and '第 3 張' in answer


def test_changing_one_and_cancelling_another(three, say):
    """Half of it would be worse than nothing"""
    answer = say('第 2 張改成送到包裝區，第 3 張取消')
    assert three.states() == [RUNNING, WAITING, WAITING, WAITING] and '分開說' in answer and not say.model.calls


def test_once_more_but_to_another_place(done, say):
    answer = say('第 1 張再做一次，不過改送門口', call('deliver', object='瓶子', place='門口'), final())
    assert orders(done)[3:] == [('deliver', 'bottle', 'door')] and '我沒有照做' not in answer and '不會拿' not in answer


def test_one_is_clear_and_the_other_is_asked_about(shop, say):
    answer = say('瓶子可以晚點，杯子先送門口', call('deliver', object='杯子', place='門口'), final())
    assert orders(shop) == [('deliver', 'cup', 'door')] and '瓶子要送到哪裡？' in answer and '杯子要送到哪裡' not in answer


@pytest.mark.parametrize('text', ['第 2 張跟第 4 張交換', '瓶子的單全部換個順序', '把單子的順序倒過來'])
def test_what_it_cannot_do_is_not_answered_with_a_list(three, say, text):
    before = three.states()
    assert '還不會' in say(text, call('list_orders'), final()) and three.states() == before


@pytest.mark.parametrize('text', ['現在的順序是什麼', '順序給我看一下', '單子的情況'])
def test_the_list_is_an_answer_when_somebody_wants_to_see_it(three, say, text):
    answer = say(text, call('list_orders'), final())
    assert '還有' in answer and '還不會' not in answer


def test_not_needed_is_no_stop(shop, say):
    say('車子不用回來', call('stop'), final('好'))
    assert not shop.cell.halted
    say('不要過來', call('stop'), final('好'))                                   # somebody stands in its way, perhaps
    assert shop.cell.halted


@pytest.mark.parametrize('text', ['門口的那張好了沒', '為什麼還沒送到門口', '門口的到了嗎'])
def test_how_is_the_one_for_the_door(three, say, text):
    answer = say(text, call('list_orders'), final())
    assert '第 2 張' in answer and '第 3 張' not in answer and '還不會' not in answer


def test_just_now(shop, say):
    shop.foreman.order('cup', 'door', '林'), shop.foreman.order('bottle', 'shelf', '補貨')
    say('剛剛那張取消', call('cancel_order', number=2), call('cancel_order', number=1), final())
    assert shop.states() == [CANCELLED, WAITING]


def test_where_to(shop, say):
    answer = say('幫我送一個杯子', final('已經送到了'))
    assert '哪裡' in answer and '貨架' in answer and not shop.book.orders


# ---- stop and the other words that need no model
def test_stop_needs_no_model(three, say):
    answer = say('停！瓶子要掉了')
    assert three.cell.halted and three.book.paused and '停' in answer and not say.model.calls


def test_stop_and_something_else(three, say):
    """Stopping comes first, and what was not done is said"""
    answer = say('停！第 3 張取消')
    assert three.cell.halted and CANCELLED not in three.states() and '「第 3 張取消」還沒有處理' in answer


def test_words_for_the_buttons(three, say):
    say('停')
    three.foreman._ask(three.book[1], '有人喊停')
    assert three.states()[0] == ASK
    assert '繼續' in say('繼續') and three.states()[0] == WAITING and not three.cell.halted
    three.cell.hand_full = True
    assert '看過了' in say('繼續') and '打開' in say('放開') and three.cell.hand_full
    say('看過了')
    assert not three.cell.hand_full


def test_bring_it_back(shop, say):
    shop.things['bottle'] = ('tray', (0.12, -0.62))
    answer = say('沒人要，拿回來放桌子右邊', call('unload', area='右邊'), final())
    assert orders(shop) == [('return', None, 'right')] and '右邊' in answer


def test_nothing_to_bring_back(shop, say):
    answer = say('拿回來放桌子右邊', call('unload', area='right'), final('放好了'))
    assert not shop.book.orders and '車上沒有東西' in answer


def test_questions_about_things_and_the_vehicle_still_work(shop, say):
    assert '充電站' in say('車子在哪裡？', call('list_places'), final('車子在充電站。'))
    assert '杯子' in say('桌上有什麼？', call('list_places'), final('沒有東西'))


# ---- from sentences that went wrong once
def test_everything_about_one_order(three, say):
    """Whatever exactly is asked about it: who wants it, since when"""
    for text in ('第 3 張是哪個人要的', '第 3 張是什麼時候下的', '第 3 張是誰要的'):
        answer = say(text, call('list_orders'), final())
        assert f'林 {three.book[3].ordered[11:16]} 下的' in answer, text


def test_a_changed_order_stays_urgent(shop, say):
    shop.order(('bottle', 'shelf'), ('cup', 'door', 'urgent'))
    shop.book.start(1)
    say('第 2 張改送貨架', call('deliver', object='杯子', place='貨架'), final())
    assert shop.states() == [RUNNING, CANCELLED, WAITING] and shop.book[3].urgent


def test_the_way_to_one_place_is_blocked(shop, say):
    """Several orders are changed at once. They keep what was different: the thing, how urgent it is"""
    shop.order(('bottle', 'shelf'), ('cup', 'packing'), ('bottle', 'packing', 'urgent'), ('cup', 'door'), ('cup', 'packing'))
    shop.book.start(1)
    answer = say('去包裝區的全部改送貨架', call('deliver', object='瓶子', place='貨架'), call('deliver', object='杯子', place='貨架'), final())
    assert shop.states() == [RUNNING, CANCELLED, CANCELLED, WAITING, CANCELLED] + [WAITING] * 3
    assert sorted((o.thing, o.place, o.urgent) for o in shop.book.all()[5:]) == [('bottle', 'shelf', True), ('cup', 'shelf', False), ('cup', 'shelf', False)]
    assert '收到 3 張：第 6 張 瓶子 → 貨架（急件）、第 7 張 杯子 → 貨架、' in answer and '第 2、3、5 張換成這些了' in answer and '哪一張' not in answer


def test_several_cancelled_and_sent_elsewhere(shop, say):
    """One thing in two words: not less, but another place"""
    shop.order(('bottle', 'shelf'), ('cup', 'packing'), ('bottle', 'packing'), ('cup', 'door'))
    shop.book.start(1)
    say('包裝區的單都取消，改送貨架', call('cancel_order', number=2), call('deliver', object='杯子', place='貨架'), call('deliver', object='瓶子', place='貨架'), final())
    assert shop.states() == [RUNNING, CANCELLED, CANCELLED, WAITING, WAITING, WAITING]
    assert sorted((o.thing, o.place) for o in shop.book.all()[4:]) == [('bottle', 'shelf'), ('cup', 'shelf')]


def test_the_model_changes_only_some_of_them(shop, say):
    """Nothing gets lost: what has no new order yet stays as it was"""
    shop.order(('bottle', 'shelf'), ('cup', 'packing'), ('bottle', 'packing'))
    shop.book.start(1)
    answer = say('去包裝區的都改送貨架', call('deliver', object='杯子', place='貨架'), *[final()] * 6)
    assert shop.states() == [RUNNING, CANCELLED, WAITING, WAITING] and '瓶子 → 貨架' in answer.split('還沒有下單的')[1]


def test_said_first_is_done_first(shop, say):
    """Also without 先: the model begins with the bottle"""
    say('杯子送門口，瓶子送貨架', call('deliver', object='瓶子', place='貨架'), call('deliver', object='杯子', place='門口'), call('deliver', object='瓶子', place='貨架'), final())
    assert orders(shop) == [('deliver', 'cup', 'door'), ('deliver', 'bottle', 'shelf')]


def test_what_was_delivered_cannot_be_fetched_again(three, say):
    """Order 1 is being done, and its bottle must not come back instead"""
    answer = say('把門口的杯子收回來', call('unload', area='right'), final('好'))
    assert len(three.book.orders) == 4 and '門口那裡沒有手臂' in answer and three.states() == [RUNNING] + [WAITING] * 3


def test_what_waits_on_the_vehicle_can_be_brought_back(shop, say):
    shop.order(('cup', 'door'))
    shop.book.start(1), shop.book.arrived(1)
    shop.things['cup'] = ('tray', (0.12, -0.62))
    say('把門口的杯子收回來', call('unload', area='right'), final('好'))
    assert orders(shop)[1:] == [('return', None, 'right')]


def test_to_the_very_front_is_no_place(three, say):
    answer = say('第 4 張移到最前面', call('go_to', place='最前面'), call('do_first', number=4), final())
    assert '第 4 張（杯子 → 包裝區）排到最前面了' in answer and '清單上沒有' not in answer


def test_not_for_now(three, say):
    """Nobody can keep an order waiting here. It is not done, and the person reads how to get it back"""
    answer = say('第 3 張先不要做', call('cancel_order', number=3), final('好，先不做。'))
    assert three.states() == [RUNNING, WAITING, CANCELLED, WAITING] and '「第 3 張再做一次」' in answer
    assert '再做一次' not in say('第 4 張不要了', call('cancel_order', number=4), final('好'))


def test_a_break_for_the_machines(three, say):
    answer = say('送完這張就休息', call('list_orders'), final('好'))
    assert '「休息」我不會做' in answer and three.states() == [RUNNING] + [WAITING] * 3 and not three.cell.halted


def test_the_model_does_not_answer(shop, say):
    assert '沒有回應' in say('杯子送門口')                                          # a script without any step raises ModelError


def test_the_model_writes_the_plural(shop, say):
    """「bottles」 stands in the sentence, so the model uses it, and was told that the arm cannot handle that"""
    answer = say('手臂把 bottles 送去門口', call('deliver', object='bottles', place='門口'), final())
    assert orders(shop) == [('deliver', 'bottle', 'door')] and 'bottles' not in answer


def test_what_somebody_goes_to_do_is_no_place(shop, say):
    for text in ('手臂好像怪怪的，需要人去維修', '等一下有人會去打掃', '我先去吃飯', '老闆去開會了', '他去休息了'):
        assert '清單上沒有' not in say(text, final('好')), text


def test_for_somebody_who_is_somewhere(shop, say):
    """A person is no place, so it is asked where that is"""
    assert '杯子要送到哪裡' in say('把杯子拿給老闆', final('好')) and not shop.book.orders
    assert '清單上沒有經理室' in say('把杯子拿到經理室', final('好')) and not shop.book.orders
