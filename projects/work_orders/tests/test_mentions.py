"""Which orders of the book a sentence speaks about. None of these sentences is in one of the graded files (sentences_*.json)"""
from types import SimpleNamespace

import pytest

import mentions
from site_data import Site

PLACES = Site('cell').places
C, B = 'cup', 'bottle'


def order(number, thing, place, by='林', urgent=False, state='waiting'):
    return SimpleNamespace(id=number, thing=thing, place=place, by=by, urgent=urgent, what='deliver' if thing else 'go', state=state)


BOOK = [order(2, C, 'door'), order(3, B, 'packing'), order(5, C, 'shelf', '王')]
LONG = [order(2, B, 'door'), order(3, C, 'packing'), order(4, B, 'packing'), order(5, C, 'door'), order(6, B, 'shelf', urgent=True)]


def meant(task, book, by=''):
    """{cancel: [numbers], first: [numbers]}, a question mark instead of the numbers when the person has to say which"""
    return {kind: [o.id for o in m.orders] if m.clear else '?' for kind, m in mentions.meant(task, book, PLACES, by)}


@pytest.mark.parametrize('task, numbers', [
    ('第 3 張取消', [3]), ('第三張取消', [3]), ('3 號不用了', [3]), ('取消第2張和第5張', [2, 5]), ('cancel order 3', [3]), ('#5 取消', [5]),
    ('瓶子那張不用了', [3]), ('包裝區那張刪掉', [3]), ('杯子去門口那張取消', [2]), ('全部取消', [2, 3, 5]), ('所有的單都不要了', [2, 3, 5]), ('杯子的都取消', [2, 5]),
    ('剛才那張不要了', [5]), ('最後一張取消', [5]), ('後面的都不用做了', [2, 3, 5]), ('杯子那張取消', '?'), ('第 9 張取消', []), ('取消', '?'), ('不用送了', '?'),
    ('除了第 3 張以外都取消', [2, 5]), ('除了瓶子那張，其餘不用做了', [2, 5]), ('只留第 5 張，其他不要了', [2, 3]), ('cancel all except order 2', [3, 5]),
    ('除了第 1 張，全部取消', [2, 3, 5]), ('除了那個，其他都取消', '?'), ('王先生那張取消', [5]), ('林下的都取消', [2, 3])])
def test_which_orders_are_meant(task, numbers):
    assert meant(task, BOOK) == {'cancel': numbers}


@pytest.mark.parametrize('task, wanted', [
    ('第二張取消好了', {'cancel': [2]}), ('取消第 3 號好了', {'cancel': [3]}), ('第 5 張不要了好了', {'cancel': [5]}), ('先做第3張好了', {'first': [3]}), ('第二張先做好了', {'first': [2]}), ('第 3 張排到最前面好了', {'first': [3]}), ('第三張優先好了', {'first': [3]}), ('門口的單全部取消。第三張優先好了', {'cancel': [2, 5], 'first': [3]}),
    ('第 3 張好了嗎', {}), ('第二張好了沒', {}), ('第 2 張好了', {}), ('第 3 張做好了嗎', {}),
    ('往門口的單都刪掉', {'cancel': [2, 5]}), ('往包裝區的單取消', {'cancel': '?'}),
    ('最後那張比較急，先做', {'first': [6]}), ('瓶子送包裝區那張比較急，先做', {'first': [4]}), ('杯子去門口的那張很急', {'first': [5]}), ('比較急的那張先做', {'first': [6]}), ('很急的先做', {'first': [6]}),
    ('排最後的那張排到最前面', {'first': [6]}), ('排最後的那張優先', {'first': [6]}), ('排最後的那張排到第 2 張前面', {'first': [6]}), ('排在最後面的那張取消', {'cancel': [6]})])
def test_everyday_words_around_it(task, wanted):
    assert meant(task, LONG) == wanted


@pytest.mark.parametrize('task', ['瓶子放到門口之前，先送杯子到貨架', '杯子放到門口之前，先把杯子拿到貨架', '瓶子送門口前先把杯子送貨架', '先把杯子送貨架'])
def test_before_that_is_about_no_order(task):
    assert meant(task, BOOK) == {}


@pytest.mark.parametrize('task, numbers', [
    ('第三張到第五張取消', [3, 4, 5]), ('第 3~5 張不要', [3, 4, 5]), ('3 號到 5 號都取消', [3, 4, 5]), ('第 5 到 3 張取消', [3, 4, 5]), ('cancel orders 2 to 4', [2, 3, 4]),
    ('第 3、5 張取消', [3, 5]), ('第三、四、六張都不用了', [3, 4, 6]), ('2、4 號刪掉', [2, 4]), ('第 2 張，第 6 張，都取消', [2, 6]), ('第 2 張不要了，第 6 張也是', [2, 6]),
    ('取消 4', [4]), ('把 4 取消', [4]), ('第 2 張到第 3 張以外的都取消', [4, 5, 6]), ('除了第 2 到第 4 張，其他都不要', [5, 6]),
    ('最後三張取消', [4, 5, 6]), ('最後面那兩張不要了', [5, 6]), ('瓶子的最後一張取消', [6]), ('把 2 號和 4 號拿掉', [2, 4]), ('第三跟第四張不做了', [3, 4]), ('不急的都取消', [2, 3, 4, 5]), ('急的都取消', [6]), ('剛剛那張杯子取消', [5]), ('杯子那兩張取消', [3, 5]), ('兩張去包裝區的取消', [3, 4]),
    ('下一張取消', [2]), ('急件取消', [6]), ('第 3 張照做，其他取消', [2, 4, 5, 6]), ('杯子的留著，其他不要了', [2, 4, 6]), ('送貨架的取消，其他不變', [6]),
    ('第十二張取消', []), ('瓶子要掉了，第 3 張取消', [3]), ('瓶子太多了，杯子的都取消', [3, 5]), ('第 2 張，3 個杯子都取消', [2]),
    ('2 到 4 都取消', [2, 3, 4]), ('把 3 跟 5 取消', [3, 5]), ('3 和 6 不要了', [3, 6]), ('5 不要了', [5]), ('取消 2、3、4', [2, 3, 4]), ('最前面那張取消', [2]), ('正在做的那張取消', []), ('現在做的這張不要了', []),
    ('倒數第二張取消', [5]), ('倒數第 1 張不要了', [6]), ('倒數兩張取消', [5, 6]), ('倒數第九張取消', []), ('每一張都取消', [2, 3, 4, 5, 6]), ('一張都不要留', [2, 3, 4, 5, 6]),
    ('瓶子的那些都不要了', [2, 4, 6]), ('麻煩幫我把所有單子都取消掉，謝謝', [2, 3, 4, 5, 6]), ('通通不要送了', [2, 3, 4, 5, 6]), ('還沒做的都取消吧', [2, 3, 4, 5, 6]),
    ('3 到 5 點的都取消', '?'), ('早上下的都取消', '?'), ('太重的都不要送', '?'), ('去樓上的都取消', '?'), ('早班的杯子都取消', '?'), ('第 3 張不需要了', [3]),
    # not clear: more than one way to read it, or more than one fits. Cancelling the wrong one is worse than asking
    ('後面兩張取消', '?'), ('前兩張取消', '?'), ('第 3 張以後的都取消', '?'), ('第 3 張前面的取消', '?'), ('第 2 個取消', '?'), ('兩張瓶子的都取消', '?'), ('取消三張', '?'), ('林的單取消', '?')])
def test_numbers_lists_and_ranges(task, numbers):
    assert meant(task, LONG) == {'cancel': numbers}


@pytest.mark.parametrize('task, both', [
    ('第 3 張取消，第 5 張先做', {'cancel': [3], 'first': [5]}), ('第 6 張先做，其他的都取消', {'first': [6], 'cancel': [2, 3, 4, 5]}), ('先做第 4 張，第 2 張不要了', {'first': [4], 'cancel': [2]}),
    ('第 5 張先做', {'first': [5]}), ('第 5 張跟第 3 張先做', {'first': [5, 3]}), ('瓶子去貨架那張插隊', {'first': [6]}), ('先送第 4 張，其他的照順序', {'first': [4]}), ('最後一張先做', {'first': [6]}),
    ('第 3 張比較趕，麻煩先做', {'first': [3]}), ('第 5 張很急，先送', {'first': [5]}), ('第 3 張不要取消', {}), ('別取消第 3 張', {}), ('不用取消了，第 5 張先做', {'first': [5]}),
    ('第 5 張很急', {'first': [5]}), ('第 4 張改成急件', {'first': [4]}),
    ('把第 5 張排到第 2 張前面', {'first': [5]}), ('第 4 張比第 2 張先做', {'first': [4]}), ('把第 5 張排到第 4 張前面', {'first': '?'}),
    ('三個杯子分別送貨架、門口、包裝區', {}), ('特別送一個瓶子到門口', {}), ('先處理瓶子去包裝區，再處理杯子去貨架', {}), ('去包裝區的瓶子先處理', {'first': [4]}), ('我要取消全部杯子', {'cancel': [3, 5]}), ('瓶子的單全部往前排', {'first': [2, 4, 6]}), ('第 5 張往前移', {'first': [5]}),
    ('最後那張提前', {'first': [6]}), ('急單先做', {'first': [6]}), ('最急的那張先做', {'first': [6]}), ('第 3 張先不要做', {'cancel': [3]}), ('先別送第 3 張', {'cancel': [3]}), ('剛剛取消的那張還是要', {}), ('取消掉的那張幫我送', {}), ('我要取消的是第 3 張', {'cancel': [3]}), ('把第 5 張拉到前面', {'first': [5]}), ('第 4 張比較趕', {'first': [4]}), ('杯子不送門口，送貨架', {}),
    ('先把第 4 張做掉', {'first': [4]}), ('第 4 張可以先做嗎？', {'first': [4]}), ('能不能先做第 5 張', {'first': [5]}), ('可以先送杯子去門口嗎', {}), ('先把杯子送到門口', {}), ('第 4 張可以取消嗎', {'cancel': [4]}),
    ('先來兩個杯子到包裝區', {}), ('先拿一個瓶子過來門口', {}), ('第 2 張不用那麼多', {}), ('不要那樣', {}), ('急的先做', {'first': [6]}), ('把急件先做完', {'first': [6]}),
    ('瓶子的先做', {'first': [2, 4, 6]}), ('去門口的那些先送', {'first': [2, 5]}), ('瓶子那張先做', {'first': '?'}), ('去包裝區的先做', {'first': [3, 4]}), ('送到包裝區的都先做', {'first': [3, 4]}), ('要送去門口的先做', {'first': [2, 5]}), ('送貨架的優先', {'first': [6]}),
    ('第 3 張取消了嗎？', {}), ('誰取消了第 3 張', {}), ('為什麼第 3 張取消了', {}), ('可以取消第 3 張嗎', {'cancel': [3]}), ('還有幾張？第 3 張取消', {'cancel': [3]}),
    ('還有幾張？', {}), ('把瓶子送到門口', {}), ('先送瓶子到門口，再送杯子到貨架', {}), ('不要停，繼續', {}), ('不急', {}), ('瓶子送門口，不要太快', {}), ('杯子送門口，不用謝', {})])
def test_two_things_at_once_and_none(task, both):
    assert meant(task, LONG) == both


@pytest.mark.parametrize('task, asked', [
    ('還有幾張？', True), ('瓶子送到了沒？', True), ('做到第幾張了', True), ('今天完成了多少張單', True), ('接下來要送什麼？', True), ('how many orders are left?', True), ('第 3 張呢？', True),
    ('第 2 張為什麼失敗了', True), ('為什麼停住了？', True), ('why did order 2 fail?', True), ('哪幾張沒有做成？', True), ('第 4 張怎麼樣了', True), ('為什麼杯子沒有送到', True),
    ('第 2 張怎麼還沒到', True), ('還要等多久', True), ('第 3 張是誰下的', True), ('幫我看一下第 3 張', True), ('第 3 張內容是什麼', True),
    ('第 3 張取消了嗎？', True), ('誰取消了第 3 張', True), ('今天送了幾個瓶子', True), ('沒做成的是哪一張？', True),
    ('把瓶子送到門口', False), ('車子在哪裡？', False), ('門口在哪裡？', False), ('第 3 張取消', False), ('沒做成的再做一次', False), ('為什麼天空是藍的', False)])
def test_is_it_a_question_about_orders(task, asked):
    assert mentions.asks(task) == asked


@pytest.mark.parametrize('task, old, new', [
    ('瓶子改送貨架', '瓶子', '改送貨架'), ('把第 3 張改到門口', '把第 3 張', '改到門口'), ('杯子換送包裝區', '杯子', '換送包裝區'), ('第 3 張改成瓶子', '第 3 張', '改成瓶子'), ('剛剛那張換成杯子', '剛剛那張', '換成杯子'), ('瓶子去門口那張改貨架', '瓶子去門口那張', '改貨架'), ('第 5 張改杯子', '第 5 張', '改杯子')])
def test_another_place_or_thing_for_an_order(task, old, new):
    assert mentions.change(task, PLACES) == (old, new)


@pytest.mark.parametrize('task, old, new', [
    ('不是門口，是貨架', '門口', '貨架'), ('說錯了，是包裝區不是貨架', '貨架', '包裝區'), ('我是說杯子，不是瓶子', '瓶子', '杯子'), ('搞錯了，不是杯子是瓶子才對', '杯子', '瓶子'), ('不是送門口，是送貨架', '門口', '貨架')])
def test_the_person_said_something_wrong(task, old, new):
    """The last order that fits what was wrong is meant"""
    o, n = mentions.change(task, PLACES)
    assert old in o and '剛剛' in o and new in n and new not in o


@pytest.mark.parametrize('task', ['把杯子送到門口', '改天再送', '改成先做第 3 張', '不是瓶子，是杯子要送到貨架', '換一個杯子送到門口', '改一下順序', '是不是瓶子', '這是杯子', '第 3 張改成急件'])
def test_no_change(task):
    assert mentions.change(task, PLACES) is None


PAST = [order(1, B, 'shelf', state='done'), order(2, C, 'door', state='failed'), order(3, C, 'packing', state='done'), order(4, None, 'shelf', state='done')]


@pytest.mark.parametrize('task, numbers', [
    ('第 2 張重做', [2]), ('第 1 張再送一次', [1]), ('再做一次第三張', [3]), ('失敗的再做一次', [2]), ('沒送到的那張重新送', [2]), ('瓶子再送一次', [1]), ('杯子再送一次', [3]), ('再來一次', [4]), ('再送一次', [3]),
    ('再送一個瓶子', [1]), ('第 2 張多送一個', [2]), ('多拿一個瓶子', [1]), ('do order 2 again', [2]), ('第 2 張跟第 3 張都重做', [2, 3]), ('第 9 張再做一次', []),
    ('把杯子送到門口', None), ('再說一次', None), ('再看一次', None), ('重量多少', None), ('這很重要', None)])
def test_once_more(task, numbers):
    found = mentions.again(task, PAST, PLACES)
    assert (found if found is None else [o.id for o in found]) == numbers


@pytest.mark.parametrize('task, old, new', [
    ('第 4 張不是瓶子，是杯子', '第 4 張', '改杯子'), ('第 2 張送錯了，應該是貨架', '第 2 張', '改貨架'), ('3 號是貨架不是包裝區', '3 號', '改貨架'), ('我剛剛說錯了，要送貨架', '剛剛', '改貨架'), ('說錯了，是瓶子', '剛剛', '改瓶子'),
    ('打錯了，應該送到包裝區', '剛剛', '改包裝區'), ('第 2 張取消改送瓶子到門口', '第 2 張', '改送瓶子到門口'), ('第 2 張不要了，換成杯子', '第 2 張', '換成杯子')])
def test_which_one_was_said_wrong(task, old, new):
    was, now = mentions.change(task, PLACES)
    assert was.startswith(old) and now == new, (was, now)


def test_just_now_means_what_this_person_has_said():
    """Meanwhile somebody else, or the timetable, has written one down as well"""
    book = [order(2, B, 'door', '林'), order(3, C, 'packing', '林'), order(4, B, 'packing', '補貨'), order(5, C, 'door', '王')]
    assert meant('剛剛那張不要了', book, '林') == {'cancel': [3]} and meant('剛才那張瓶子取消', book, '林') == {'cancel': [2]}
    assert meant('剛剛那張不要了', book, '陳') == {'cancel': [5]}                # has said nothing that is still waiting: as it is on the list
    assert meant('最後一張不要了', book, '林') == {'cancel': [5]}
    assert meant('我剛下的那張可以取消嗎', book, '林') == {'cancel': [3]} and meant('把我的單都取消', book, '林') == {'cancel': [2, 3]}
    assert meant('把我的單都取消', book) == {'cancel': '?'}                     # nobody has said who is speaking
    assert [o.id for o in mentions.again('一樣的東西再送一個去門口', book, PLACES, '林')] == [3]          # the door is where it goes now
    assert [o.id for o in mentions.again('再送一次', book, PLACES, '林')] == [3] and [o.id for o in mentions.again('剛剛那個再多送一個', book, PLACES, '林')] == [3]
    assert mentions.again('昨天那張再做一次', book, PLACES, '林') == []


@pytest.mark.parametrize('task, numbers', [
    ('單號 4 取消', [4]), ('取消單號 3', [3]), ('訂單 4 取消', [4]), ('取消一張就好，第 3 張', [3]), ('只要取消一張，第 5 張', [5]), ('剛才說的那個不算', [6]), ('剛剛那張不算', [6])])
def test_more_ways_to_say_which(task, numbers):
    assert meant(task, LONG, by='林') == {'cancel': numbers}


def test_all_once_more_means_those_that_are_over():
    """「全部重來」 with six orders in the book must not give six more"""
    past = [order(1, C, 'door', state='done'), order(2, B, 'shelf', state='cancelled'), order(3, C, 'packing'), order(4, B, 'packing', state='running')]
    assert [o.id for o in mentions.again('全部再做一次', past, PLACES, '林')] == [1, 2] and mentions.again('全部重來', past[2:], PLACES, '林') == []
    assert [o.id for o in mentions.again('第 4 張再做一次', past, PLACES, '林')] == [4]


@pytest.mark.parametrize('task, numbers', [
    ('剛剛取消的那張還是要', [3]), ('取消錯了，剛剛那張還是要送', [3]), ('取消掉的那張幫我救回來', [3]), ('被取消的杯子還是要送', [3]), ('把第 2 張恢復', [2]), ('取消的都要送', [2, 3]), ('不要取消第 2 張，還是要送', [2])])
def test_a_cancelled_one_after_all(task, numbers):
    past = [order(1, C, 'door', state='done'), order(2, B, 'shelf', state='cancelled'), order(3, C, 'packing', state='cancelled'), order(4, B, 'packing', state='done')]
    assert [o.id for o in mentions.again(task, past, PLACES, '林') or []] == numbers and not mentions.parts(task, past, PLACES)


def test_backwards_after_the_order_was_changed():
    """第 6 張 was put first: the last but one of the list is another one than the last but one that was given"""
    changed = [LONG[-1], *LONG[:-1]]
    assert meant('倒數第二張取消', changed) == {'cancel': '?'} and meant('倒數第三張取消', LONG) == {'cancel': [4]}
    assert meant('最後一張移到最前面', changed) == {'first': '?'} and meant('最後一張移到最前面', LONG) == {'first': [6]} and meant('最新的那張先做', changed) == {'first': [6]}


@pytest.mark.parametrize('task, mixed', [
    ('第 2 張改送貨架，第 3 張取消', True), ('第 3 張取消，第 2 張改成杯子', True), ('2 號改貨架，3 號改門口', True), ('第 2 張換成杯子，第 5 張先做', True), ('瓶子那張改送貨架，杯子那張改送門口', True),
    ('第 2 張改送貨架', False), ('第 3 張取消，改成杯子', False), ('取消第 3 張，改送瓶子到門口', False), ('第 3 張取消，第 5 張先做', False), ('第 2 張換地方，改門口', False), ('說錯了，是貨架不是門口', False),
    ('第 2 張改成先做', False), ('杯子送門口，瓶子改送貨架', False)])
def test_only_one_change_at_a_time(task, mixed):
    assert mentions.mixed(task, PLACES) == mixed
