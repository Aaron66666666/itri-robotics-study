"""From a sentence to orders in the book. The model is a script here; what the real one does is measured by eval_desk.py"""
import pytest

from book import ASK, CANCELLED, DONE, RUNNING, WAITING
import desk as desk_module
from robot_agent.llm import ScriptedModel
from robot_agent.messages import Message, ToolCall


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


# ---- stop and the other words that need no model
def test_stop_needs_no_model(three, say):
    answer = say('停！瓶子要掉了')
    assert three.cell.halted and three.book.paused and '停' in answer and not say.model.calls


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


def test_the_model_does_not_answer(shop, say):
    assert '沒有回應' in say('杯子送門口')                                          # a script without any step raises ModelError
