"""What a sentence says about things, places and orders. None of these sentences is in sentences_24.json or sentences_12.json"""
from types import SimpleNamespace

import pytest

from site_data import Site
import wishes

PLACES = Site('cell').places
C, B = 'cup', 'bottle'


def read(task):
    return wishes.read(task, PLACES)


@pytest.mark.parametrize('task, pairs', [
    ('把瓶子送到門口', [(B, 'door')]),
    ('杯子送門口，瓶子送包裝區', [(C, 'door'), (B, 'packing')]),
    ('請把杯子和瓶子一起帶到門口', [(C, 'door'), (B, 'door')]),
    ('杯子、瓶子都要送包裝區', [(C, 'packing'), (B, 'packing')]),
    ('貨架跟門口都要一個瓶子', [(B, 'shelf'), (B, 'door')]),
    ('瓶子先放上車，再載去貨架', [(B, 'shelf')]),
    ('杯子送去門口，瓶子也一樣', [(C, 'door'), (B, 'door')]),
    ('我在包裝桌，要一個杯子', [(C, 'packing')]),
    ('不要送杯子，送瓶子到貨架', [(B, 'shelf')]),
    ('杯子不要送貨架，送門口', [(C, 'door')]),
    ('不是瓶子，是杯子要送到貨架', [(C, 'shelf')]),
    ('瓶子送貨架，不用送門口', [(B, 'shelf')]),
    ('Take the bottle to the shelf, then the cup to the packing area', [(B, 'shelf'), (C, 'packing')]),
    ('Bring the cup and the bottle to the door', [(C, 'door'), (B, 'door')]),
    ('可以幫我把瓶子送到門口嗎？', [(B, 'door')]),
    ('瓶子送到門口了嗎？', []), ('我已經把瓶子送到門口了', []), ('瓶子送到貨架了', []), ('我把杯子拿去門口了', []), ('瓶子該送到門口了', [(B, 'door')]), ('瓶子送到門口就好了', [(B, 'door')]),
    ('可以把杯子送去貨架了', [(C, 'shelf')]), ('瓶子送到門口要多久？', []), ('門口在哪裡？', []), ('瓶子不要送了', []),
    ('車子去門口', []), ('杯子拿去三樓', []),
])
def test_what_is_to_be_brought_where(task, pairs):
    w = read(task)
    assert sorted(w.needed) == sorted(pairs), w
    assert set(pairs) <= w.allowed


def test_one_thing_with_an_unknown_place_does_not_get_the_place_of_the_other():
    w = read('瓶子拿去二樓，杯子拿去門口')
    assert w.needed == [(C, 'door')] and w.allowed == {(C, 'door')} and w.nowhere == {'二樓'}


def test_two_things_and_two_places_in_one_breath():
    """Each with each, or the first with the first? Code does not decide that, but every one of the four has to come up"""
    w = read('把瓶子和杯子送到貨架和門口')
    assert w.allowed == {(t, p) for t in (B, C) for p in ('shelf', 'door')}
    assert w.missing([(B, 'shelf'), (C, 'door')]) == [] and w.missing([(B, 'shelf')]) != []


@pytest.mark.parametrize('task, pairs, drives', [
    ('瓶子送包裝區，然後車子去門口', [(B, 'packing')], ['door']), ('去門口等我', [], ['door']), ('杯子送貨架，再送門口', [(C, 'shelf'), (C, 'door')], []),
    ('瓶子送過來，我在門口', [(B, 'door')], []), ('我在門口，瓶子送過來', [(B, 'door')], []), ('先去貨架再去門口', [], ['shelf', 'door']),
    ('杯子送貨架，送完就停在貨架', [(C, 'shelf')], []), ('不要去門口，去貨架', [], ['shelf']), ('車子在貨架嗎？', [], []), ('回充電站', [], ['charger'])])
def test_drives_without_a_thing(task, pairs, drives):
    w = read(task)
    assert (w.needed, w.drives) == (pairs, drives)


@pytest.mark.parametrize('task, unsure', [('瓶子麻煩一下，貨架', {B}), ('瓶子送到門口了嗎？', set()), ('杯子不用了', set()), ('把瓶子送到門口', set()), ('杯子拿去三樓', set())])
def test_things_nobody_knows_where_they_shall_go(task, unsure):
    assert read(task).unsure <= unsure


def test_what_is_still_missing():
    w = read('杯子送門口，瓶子送包裝區')
    assert w.missing([]) == [(C, 'door'), (B, 'packing')] and w.missing([(C, 'door')]) == [(B, 'packing')]
    assert w.missing([(C, 'door'), (B, 'packing')]) == []


@pytest.mark.parametrize('task, things', [('把椅子和瓶子送到門口', {'椅子'}), ('把螺絲起子送到門口', {'螺絲起子'}), ('把瓶子送到門口', set()),
                                          ('把東西送到門口', set()), ('把車子開到門口', set()), ('把這個瓶子跟那個杯子送到門口', set())])
def test_things_the_arm_has_no_setting_for(task, things):
    assert read(task).unknown == things


@pytest.mark.parametrize('task, urgent', [('瓶子急著要，送門口', True), ('立刻把瓶子送到門口', True), ('瓶子盡快送門口', True), ('ASAP: bottle to the door', True),
                                          ('不急，瓶子有空再送門口', False), ('瓶子送門口', False), ('先送瓶子去門口，再送杯子去貨架', False), ('不用趕，慢慢送', False), ('快點，杯子送門口', True), ('杯子送門口，快一點', True), ('不用快，瓶子送門口', False)])
def test_urgent(task, urgent):
    assert read(task).urgent == urgent


@pytest.mark.parametrize('task, n', [('送兩個杯子到門口', {C: 2}), ('門口要 3 個瓶子', {B: 3}), ('杯子送門口', {}), ('送一個杯子到門口', {}), ('第 2 張杯子的取消', {}),
                                     ('two cups to the door', {C: 2}), ('門口要兩個瓶子和三個杯子', {B: 2, C: 3}), ('貨架缺杯子兩個', {C: 2}), ('瓶子跟杯子各要三個，送門口', {B: 3, C: 3}), ('門口跟貨架各一個杯子', {})])
def test_how_many(task, n):
    assert read(task).count == n


@pytest.mark.parametrize('task, pairs, places', [
    ('把螺絲起子拿去包裝區', [], {'packing'}), ('雨傘送貨架', [], {'shelf'}), ('運一箱零件到門口', [], {'door'}), ('把那個送到貨架', [], {'shelf'}), ('送去門口', [], {'door'}),
    ('杯子送門口，報紙拿去包裝區', [(C, 'door')], {'packing'}), ('先把扳手送到門口，再把瓶子送到貨架', [(B, 'shelf')], {'door'}), ('杯子送門口，再把零件拿去包裝區', [(C, 'door')], {'packing'}),
    ('杯子送門口，然後再送去貨架', [(C, 'door'), (C, 'shelf')], set()), ('送到門口，要瓶子', [(B, 'door')], set()),
    ('車子送去充電站', [], set()), ('帶我去包裝區', [], set()), ('去門口', [], set())])
def test_something_nobody_named_is_no_empty_drive(task, pairs, places):
    """「把雨傘送到貨架」: the vehicle must not be sent there with nothing on it"""
    w = read(task)
    assert (sorted(w.needed), w.nothing_for) == (sorted(pairs), places), w
    assert not w.drives if places else True


@pytest.mark.parametrize('task, later', [
    ('後天把瓶子送到門口', True), ('三點半送一個杯子到貨架', True), ('14:30 瓶子送門口', True), ('半小時後把杯子送到門口', True), ('每天早上送一個杯子去包裝區', True),
    ('要是杯子沒了就再送一個到貨架', True), ('貨架一空就補瓶子', True), ('等王先生來了再把杯子送到門口', True), ('改天再把瓶子送去貨架', True), ('下午把瓶子送到貨架', True),
    ('bring a cup to the door at 3 pm', True), ('if the shelf is empty, bring a cup', True),
    ('把瓶子送到門口', False), ('等一下再把瓶子送去門口', False), ('等瓶子送完再送杯子去貨架', False), ('中午前把杯子送到門口', False), ('九點以前送一個瓶子到貨架', False),
    ('快一點把杯子送到門口', False), ('如果可以，把杯子送到門口', False), ('可以的話瓶子送貨架', False), ('早點把杯子送到門口', False), ('早上好，把杯子送到門口', False),
    ('第一點，把杯子送到門口', False), ('杯子送貨架，送完就停在貨架', False), ('先送杯子去貨架，送完再送瓶子去門口', False), ('把杯子送到門口，謝謝', False)])
def test_for_later_or_under_a_condition(task, later):
    assert bool(wishes.not_now(task)) == later, wishes.not_now(task)


@pytest.mark.parametrize('task, old', [('瓶子改送貨架', '瓶子'), ('把第 3 張改到門口', '把第 3 張'), ('杯子換送包裝區', '杯子'), ('把杯子送到門口', None), ('改天再送', None), ('改成先做第 3 張', None)])
def test_another_place_for_an_order(task, old):
    assert (wishes.change(task) or (None,))[0] == old


# ---- orders that are in the book already
def order(number, thing, place, by='林', urgent=False):
    return SimpleNamespace(id=number, thing=thing, place=place, by=by, urgent=urgent, what='deliver' if thing else 'go')


BOOK = [order(2, C, 'door'), order(3, B, 'packing'), order(5, C, 'shelf', '王')]


@pytest.mark.parametrize('task, numbers', [
    ('第 3 張取消', [3]), ('第三張取消', [3]), ('3 號不用了', [3]), ('取消第2張和第5張', [2, 5]), ('cancel order 3', [3]), ('#5 取消', [5]),
    ('瓶子那張不用了', [3]), ('包裝區那張刪掉', [3]), ('杯子去門口那張取消', [2]), ('全部取消', [2, 3, 5]), ('所有的單都不要了', [2, 3, 5]), ('杯子的都取消', [2, 5]),
    ('剛才那張不要了', [5]), ('最後一張取消', [5]), ('後面的都不用做了', [2, 3, 5]), ('杯子那張取消', [2, 5]), ('第 9 張取消', []), ('取消', [2, 3, 5]),
    ('除了第 3 張以外都取消', [2, 5]), ('除了瓶子那張，其餘不用做了', [2, 5]), ('只留第 5 張，其他不要了', [2, 3]), ('cancel all except order 2', [3, 5]), ('除了第 1 張，全部取消', [2, 3, 5]),
    ('王先生那張取消', [5]), ('林下的都取消', [2, 3])])
def test_which_orders_are_meant(task, numbers):
    assert [o.id for o in wishes.which(task, BOOK, PLACES).orders] == numbers


@pytest.mark.parametrize('task, clear', [('杯子那張取消', False), ('杯子的都取消', True), ('瓶子那張取消', True), ('取消第2張和第5張', True), ('全部取消', True), ('取消', False), ('不用送了', False),
                                         ('除了第 3 張都取消', True), ('除了那個，其他都取消', False)])
def test_is_it_clear_which_one(task, clear):
    assert wishes.which(task, BOOK, PLACES).clear == clear


@pytest.mark.parametrize('task, kind', [
    ('取消第 3 張', 'cancel'), ('杯子不用送了', 'cancel'), ('瓶子那張算了', 'cancel'), ('delete order 2', 'cancel'), ('第 3 張先做', 'first'), ('瓶子那張插隊', 'first'),
    ('把第 3 張排前面', 'first'), ('還有幾張？', 'ask'), ('瓶子送到了沒？', 'ask'), ('做到第幾張了', 'ask'), ('今天完成了多少張單', 'ask'), ('接下來要送什麼？', 'ask'),
    ('how many orders are left?', 'ask'), ('把瓶子送到門口', None), ('車子在哪裡？', None), ('先送瓶子到門口，再送杯子到貨架', None), ('門口在哪裡？', None)])
def test_what_it_is_about(task, kind):
    assert wishes.about_orders(task) == kind


@pytest.mark.parametrize('task, brake', [
    ('停', True), ('停下來！', True), ('停！瓶子要掉了', True), ('車子先停一下', True), ('小心', True), ('等一下！', True), ('別動', True), ('stop', True), ('危險', True),
    ('快停，前面有人', True), ('等一下再把瓶子送去門口', False), ('把瓶子送到停車場', False), ('送完停在門口', False), ('不要停', False), ('小心一點，把瓶子送到門口', False),
    ('把瓶子送到門口', False), ('等等杯子也要送貨架', False)])
def test_when_it_brakes(task, brake):
    assert wishes.brake(task, PLACES) == brake
