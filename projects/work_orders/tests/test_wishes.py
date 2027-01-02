"""What a sentence says about things, places and orders. None of these sentences is in sentences_24.json or sentences_12.json"""
import pytest

from robot_agent.vehicle_tools import Place
from site_data import Site
import wishes
import words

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
    ('三個杯子分別送貨架、門口、包裝區', [(C, 'shelf'), (C, 'door'), (C, 'packing')]), ('特別送一個瓶子到門口', [(B, 'door')]), ('為什麼還沒送到門口', []),
    ('把手臂桌上那個瓶子載去門口', [(B, 'door')]), ('杯子先放著，瓶子送門口', [(B, 'door')]), ('把杯子拿過去門口那邊放著', [(C, 'door')]), ('送個瓶子到包裝區擺著', [(B, 'packing')]), ('杯子先放著不要送貨架', []),
    ('瓶子可以晚點，杯子先送門口', [(C, 'door')]), ('等等再送瓶子，先送杯子到貨架', [(C, 'shelf')]), ('先拿瓶子，再拿杯子，都送到門口', [(B, 'door'), (C, 'door')]), ('瓶子送貨架，杯子先送門口', [(C, 'door'), (B, 'shelf')]),
    ('先送瓶子到門口，杯子先送貨架', [(B, 'door'), (C, 'shelf')]), ('門口的客人要一個杯子', [(C, 'door')]), ('兩種東西各送一個去門口', [(C, 'door'), (B, 'door')]),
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
    ('送完杯子再送瓶子去貨架', [(B, 'shelf')]), ('等瓶子送完再送杯子去貨架', [(C, 'shelf')]), ('瓶子送完就送杯子到門口', [(C, 'door')]), ('做完這張再送一個杯子到門口', [(C, 'door')]),
    ('先送杯子去貨架，送完再送瓶子去門口', [(C, 'shelf'), (B, 'door')]), ('杯子送門口，送完再送瓶子去貨架', [(C, 'door'), (B, 'shelf')]),
    ('瓶子去包裝區那張先做', []), ('送到門口的那一張不用了', []), ('第 3 張送到門口了嗎', []), ('把那張桌子上的杯子送到門口', [(C, 'door')]), ('再開一張單，杯子送貨架', [(C, 'shelf')]),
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


@pytest.mark.parametrize('task', ['它什麼時候會到門口？', '它等一下會去包裝區嗎？', '車子幾點到門口', '機器人會送瓶子到門口嗎', '杯子何時會送到貨架', '車子會先去哪裡？', '杯子會送到門口嗎'])
def test_a_question_about_what_will_be(task):
    w = read(task)
    assert (w.needed, w.loose, w.drives) == ([], [], [])


@pytest.mark.parametrize('task, pairs, drives', [('可以送一個杯子到門口嗎？', [(C, 'door')], []), ('能不能去門口？', [], ['door']), ('我會在門口等，可以送一個杯子過來嗎', [(C, 'door')], []),
                                                 ('下午會議要一個杯子，送到包裝區', [(C, 'packing')], [])])
def test_a_polite_wish_is_still_one(task, pairs, drives):
    w = read(task)
    assert (w.needed, w.drives) == (pairs, drives)


@pytest.mark.parametrize('task, stops', [('等一下會先做哪一張？', False), ('機器人等等要做什麼', False), ('等一下換誰的', False), ('等一下會撞到！', True), ('等一下那是什麼', True), ('等一下！', True), ('等等，要撞到了', True)])
def test_wait_is_no_stop_when_it_asks_what_comes_next(task, stops):
    assert wishes.brake(task, PLACES) == stops


@pytest.mark.parametrize('task', ['我要先去包裝區補貨', '我先去門口等', '我去貨架看一下', '我們現在過去門口', '我等一下會到包裝區', '老闆去貨架了', '取消今天的任務，我要先去包裝區'])
def test_a_person_goes_there_and_not_the_vehicle(task):
    assert read(task).drives == []


@pytest.mark.parametrize('task, place', [('你去門口', 'door'), ('我要車子去門口', 'door'), ('我要你去門口', 'door'), ('幫我去門口', 'door'), ('我好了，去門口', 'door'), ('我想讓車子去貨架', 'shelf'), ('帶我去門口', 'door')])
def test_the_vehicle_goes_there(task, place):
    assert read(task).drives == [place]


@pytest.mark.parametrize('task', ['我在門口，送一個杯子過來', '我要去門口，送一個杯子過來'])
def test_where_the_person_is_or_will_be(task):
    w = read(task)
    assert (w.needed, w.drives) == ([(C, 'door')], [])


@pytest.mark.parametrize('task, steps', [
    ('瓶子先去貨架再去門口', [(B, 'shelf'), (None, 'door')]), ('先去充電站，再把杯子送到門口', [(None, 'charger'), (C, 'door')]), ('杯子送門口，車子先去充電站', [(None, 'charger'), (C, 'door')]),
    ('瓶子送貨架，杯子先送門口，最後車子回充電站', [(C, 'door'), (B, 'shelf'), (None, 'charger')]),
    ('瓶子送到貨架，送完回充電站', [(B, 'shelf'), (None, 'charger')]), ('送完就回充電站', [(None, 'charger')]), ('全部送完回充電站', [(None, 'charger')]), ('都做完以後，車子回充電站', [(None, 'charger')]),
    ('送完杯子跟瓶子就回充電站', [(None, 'charger')]), ('杯子送完以後送瓶子到門口', [(B, 'door')]), ('杯子送到了再送瓶子去貨架', [(B, 'shelf')]), ('送完第 3 張就去門口', [(None, 'door')]), ('瓶子送到了門口', []), ('杯子不要送貨架，送門口', [(C, 'door')]),
    ('杯子送到門口，送完回來拿瓶子去貨架', [(C, 'door'), (B, 'shelf')]), ('杯子送到門口就送瓶子去貨架', [(C, 'door'), (B, 'shelf')]),
    ('杯子送到門口後回充電站', [(C, 'door'), (None, 'charger')]), ('杯子送到門口之後再送瓶子去貨架', [(C, 'door'), (B, 'shelf')]), ('瓶子送貨架後車子去門口', [(B, 'shelf'), (None, 'door')]),
    ('杯子送門口之前先送瓶子去貨架', [(B, 'shelf'), (C, 'door')]), ('瓶子去貨架前，先把杯子送門口', [(C, 'door'), (B, 'shelf')]), ('杯子送到門口那邊以前先送瓶子去貨架', [(B, 'shelf'), (C, 'door')]),
    ('瓶子送到門口那邊之後車子開回充電站', [(B, 'door'), (None, 'charger')]), ('杯子去門口那邊後回充電站', [(C, 'door'), (None, 'charger')]), ('瓶子送到門口就讓車子回充電站', [(B, 'door'), (None, 'charger')]),
    ('門口要瓶子以前先把杯子送到貨架', [(C, 'shelf'), (B, 'door')]), ('先去充電站，再瓶子要兩個，送包裝區', [(None, 'charger'), (B, 'packing')]), ('去門口，帶一個瓶子', [(B, 'door')]),
    ('杯子的都不用送了，然後送杯子到貨架', [(C, 'shelf')]), ('瓶子的都不用送了；送瓶子到貨架', [(B, 'shelf')]), ('杯子送門口、瓶子送貨架', [(C, 'door'), (B, 'shelf')]), ('門口要杯子、貨架要瓶子', [(C, 'door'), (B, 'shelf')]), ('杯子送貨架，先水杯、空瓶子送門口', [(C, 'door'), (B, 'door'), (C, 'shelf')]),
    ('瓶子送到包裝區後門口要一個杯子', [(B, 'packing'), (C, 'door')]), ('瓶子送到後門', []),
    ('瓶子送到門口就好', [(B, 'door')]), ('包裝區那邊、門口各送一個瓶子', [(B, 'packing'), (B, 'door')]), ('杯子送到門口後面', [(C, 'door')]),
    ('杯子送門口，貨架也是', [(C, 'door'), (C, 'shelf')]), ('杯子送門口，貨架也要', [(C, 'door'), (C, 'shelf')]), ('杯子送貨架，門口也有人', [(C, 'shelf')])])
def test_deliveries_and_drives_in_one_line(task, steps):
    assert read(task).steps == steps


@pytest.mark.parametrize('task, unsure', [('瓶子麻煩一下，貨架', {B}), ('瓶子送到門口了嗎？', set()), ('杯子不用了', set()), ('把瓶子送到門口', set()), ('杯子拿去三樓', set())])
def test_things_nobody_knows_where_they_shall_go(task, unsure):
    assert read(task).unsure <= unsure


def test_what_is_still_missing():
    w = read('杯子送門口，瓶子送包裝區')
    assert w.missing([]) == [(C, 'door'), (B, 'packing')] and w.missing([(C, 'door')]) == [(B, 'packing')]
    assert w.missing([(C, 'door'), (B, 'packing')]) == []


@pytest.mark.parametrize('task, things', [('杯子送到門口，送完回來拿瓶子去貨架', set()), ('把椅子和瓶子送到門口', {'椅子'}), ('把螺絲起子送到門口', {'螺絲起子'}), ('把瓶子送到門口', set()),
                                          ('把東西送到門口', set()), ('把車子開到門口', set()), ('把這個瓶子跟那個杯子送到門口', set())])
def test_things_the_arm_has_no_setting_for(task, things):
    assert read(task).unknown == things


@pytest.mark.parametrize('task, urgent', [('急！杯子還有空瓶子都拿到門口', True), ('有空的話送瓶子到門口', False), ('瓶子急著要，送門口', True), ('立刻把瓶子送到門口', True), ('瓶子盡快送門口', True), ('ASAP: bottle to the door', True),
                                          ('不急，瓶子有空再送門口', False), ('瓶子送門口', False), ('先送瓶子去門口，再送杯子去貨架', False), ('不用趕，慢慢送', False), ('快點，杯子送門口', True), ('杯子送門口，快一點', True), ('杯子送門口，要快', True), ('快送瓶子去貨架', True), ('把快遞拿去門口', False), ('送瓶子去貨架，五分鐘內要到', True), ('10 分鐘內把杯子送到門口', True), ('半小時內送一個瓶子到門口', True), ('兩小時內送一個瓶子到門口', False), ('不用快，瓶子送門口', False)])
def test_urgent(task, urgent):
    assert read(task).urgent == urgent


@pytest.mark.parametrize('task, n', [
    ('送兩個杯子到門口', {(C, 'door'): 2}), ('門口要 3 個瓶子', {(B, 'door'): 3}), ('杯子送門口', {}), ('送一個杯子到門口', {}), ('two cups to the door', {(C, 'door'): 2}),
    ('門口要兩個瓶子和三個杯子', {(B, 'door'): 2, (C, 'door'): 3}), ('貨架缺杯子兩個', {(C, 'shelf'): 2}), ('瓶子跟杯子各要三個，送門口', {(B, 'door'): 3, (C, 'door'): 3}),
    ('門口跟貨架都要兩個杯子', {(C, 'door'): 2, (C, 'shelf'): 2}), ('杯子跟瓶子都送兩個去門口', {(C, 'door'): 2, (B, 'door'): 2}),
    ('門口跟貨架各一個杯子', {}), ('門口跟貨架各送兩個杯子', {(C, 'door'): 2, (C, 'shelf'): 2}), ('兩個杯子送門口和貨架', {}), ('兩個杯子，一個送門口，一個送貨架', {}),
    ('瓶子拿三個去門口', {(B, 'door'): 3}), ('杯子請幫我拿兩個到貨架', {(C, 'shelf'): 2}), ('杯子送貨架，兩個', {(C, 'shelf'): 2}), ('要四個瓶子，送門口', {(B, 'door'): 4}), ('杯子*4 包裝區', {(C, 'packing'): 4}),
    ('瓶子 x 3，送去門口', {(B, 'door'): 3}), ('cups x2 to the shelf', {(C, 'shelf'): 2}), ('送兩次瓶子去門口', {(B, 'door'): 2}), ('杯子三個送門口，一個送貨架', {(C, 'door'): 3}), ('送十個瓶子到門口', {(B, 'door'): 10}),
    ('杯子跟瓶子兩個都送門口', {}), ('兩個乾淨的杯子送門口', {(C, 'door'): 2}), ('一次送兩個杯子到門口', {(C, 'door'): 2}), ('第二個瓶子送門口', {}), ('兩個人在門口等，送一個杯子過去', {}), ('杯子送到門口，5 分鐘內', {}),
    ('送三個瓶子，兩個到門口一個到貨架', {(B, 'door'): 2}), ('杯子四個，門口兩個包裝區兩個', {(C, 'door'): 2, (C, 'packing'): 2}), ('瓶子兩個到門口三個到貨架', {(B, 'door'): 2, (B, 'shelf'): 3}),
    ('五個杯子，三個送門口，兩個送貨架', {(C, 'door'): 3, (C, 'shelf'): 2}), ('瓶子杯子各一，送貨架', {}), ('杯子兩個門口，三個貨架', {(C, 'door'): 2, (C, 'shelf'): 3})])
def test_how_many(task, n):
    w = read(task)
    assert {k: v for k, v in w.count.items() if k in w.allowed} == n and not w.unclear, w


@pytest.mark.parametrize('task, word', [
    ('送十五個杯子到門口', '十五個'), ('門口要 20 個瓶子', '20 個'), ('一打瓶子送貨架', '一打'), ('送幾個杯子去門口', '幾個'), ('送兩三個瓶子到貨架', '兩三個'), ('一些杯子送門口', '一些'),
    ('三個杯子送門口和貨架', '三個'), ('杯子和瓶子送貨架，要三個', '三個'),
    ('送五個瓶子，兩個到門口一個到貨架', '五個'), ('送三個瓶子，兩個到門口', '三個'), ('四個杯子，門口和貨架各一個', '四個')])
def test_a_number_nobody_can_be_sure_about(task, word):
    """Asked back instead of guessed"""
    assert word.replace(' ', '') in read(task).unclear.replace(' ', '')


@pytest.mark.parametrize('task', ['貨架有幾個瓶子？', '送了幾個瓶子到門口', '第 2 張杯子的取消', '要送幾個瓶子到門口？', '杯子送門口', '半小時後送杯子到門口', '兩個門口'])
def test_numbers_that_are_no_amount(task):
    assert not read(task).unclear


@pytest.mark.parametrize('task, pairs', [
    ('門口沒有杯子了', [(C, 'door')]), ('貨架的杯子用完了', [(C, 'shelf')]), ('包裝區的瓶子不夠了', [(B, 'packing')]), ('門口快沒有瓶子了', [(B, 'door')]), ('the shelf is out of cups', [(C, 'shelf')]),
    ('貨架沒有瓶子了嗎？', []), ('門口沒有人要杯子', []), ('車上沒有杯子了', []), ('瓶子用完了', []), ('貨架有瓶子了', [])])
def test_a_place_has_run_out_of_something(task, pairs):
    """Nobody says that to the foreman without wanting a new one"""
    assert read(task).needed == pairs


@pytest.mark.parametrize('task, pairs', [
    ('桌上的東西都送到門口', [(B, 'door'), (C, 'door')]), ('所有東西送貨架', [(B, 'shelf'), (C, 'shelf')]), ('把全部的東西拿去包裝區', [(B, 'packing'), (C, 'packing')]), ('把東西送到門口', [])])
def test_everything(task, pairs):
    assert sorted(read(task).needed) == pairs and not read(task).unknown


@pytest.mark.parametrize('task, pairs', [
    ('輕輕地把瓶子送到貨架', [(B, 'shelf')]), ('瓶子不急，送貨架就好', [(B, 'shelf')]), ('杯子不用趕，送到門口', [(C, 'door')]), ('算了，改送杯子到門口', [(C, 'door')]), ('不用急，慢慢送杯子到門口就好', [(C, 'door')]), ('杯子好好地送到門口', [(C, 'door')]), ('麻煩小心一點送瓶子去門口', [(B, 'door')]), ('趕緊送瓶子到貨架', [(B, 'shelf')])])
def test_how_it_is_to_be_done_is_no_thing(task, pairs):
    w = read(task)
    assert w.needed == pairs and not w.unknown


@pytest.mark.parametrize('task, pairs', [('除了瓶子，其他都送到門口', [(C, 'door')]), ('除了杯子，瓶子也送到門口', [(C, 'door'), (B, 'door')]), ('杯子送到門口給王先生', [(C, 'door')]), ('拿一個瓶子去門口給小陳', [(B, 'door')]), ('各一個送貨架', []), ('為什麼還沒送到門口', []),
                                         ('五分鐘內送一個瓶子到貨架', [(B, 'shelf')]), ('十點前拿杯子去門口', [(C, 'door')]), ('隨便送一個到門口', []), ('半小時內送瓶子到包裝區', [(B, 'packing')])])
def test_no_strange_things(task, pairs):
    w = read(task)
    assert w.needed == pairs and not w.unknown and not w.nowhere


@pytest.mark.parametrize('task, places', [
    ('把貨架上的杯子拿到門口', {'shelf'}), ('從包裝區拿瓶子到貨架', {'packing'}), ('把杯子從門口送到包裝區', {'door'}), ('門口的瓶子拿去貨架', {'door'}), ('bring the cup from the shelf to the door', {'shelf'}),
    ('手臂桌上的杯子送到門口', set()), ('從充電站出發，把杯子送到門口', set()), ('杯子送到門口的桌上', set()), ('車子從貨架開到門口', set()), ('包裝區的瓶子用完了', set()), ('門口的人要一個杯子', set()),
    ('送一個杯子給貨架的人', set()), ('把桌上的瓶子送到門口', set()), ('杯子送貨架，貨架的瓶子不要動', set()), ('送去門口的杯子要兩個', set()), ('去門口的瓶子改去包裝區', set()), ('到貨架的杯子改送門口', set()),
    ('把門口的杯子收回來', {'door'}), ('貨架上的瓶子幫我拿回來', {'shelf'}), ('把瓶子拿回來', set()), ('沒人要，拿回來放桌子右邊', set()), ('門口的客人不要了，把杯子拿回來', set())])
def test_the_arm_only_takes_from_its_own_table(task, places):
    """Nothing can be picked up at the shelf. Bringing another one from the table is not what was asked for"""
    w = read(task)
    assert w.taken_from == places
    assert not places or not w.needed and not w.allowed


@pytest.mark.parametrize('task, place', [('瓶子送去 B 區', 'B 區'), ('把杯子拿到 2 樓', '2 樓'), ('杯子送到會議室', '會議室'), ('瓶子送到A區', 'A區'), ('杯子送去 3F', '3F'), ('杯子送到 門口', None), ('把杯子拿到門口 2 次', None), ('現在進行到哪了', None), ('做到哪一步', None), ('杯子送到哪裡了', None), ('送到哪', None)])
def test_a_place_on_no_list(task, place):
    assert read(task).nowhere == ({place} if place else set())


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


@pytest.mark.parametrize('task, pairs, undecided', [
    ('瓶子該不該送到門口呢', [], False), ('要不要把瓶子送去包裝區？', [], False), ('杯子送貨架，瓶子我再想想', [(C, 'shelf')], True), ('把杯子送到門口…我考慮一下', [], True),
    ('瓶子送門口，還沒決定', [], True), ('不確定要不要送杯子到門口', [], True), ('瓶子該不該送到門口，我再想一下', [], True), ('杯子送貨架，瓶子再看看', [(C, 'shelf')], True), ('能不能把杯子送到門口', [(C, 'door')], False), ('把瓶子送到門口好不好', [(B, 'door')], False),
    ('可不可以幫我送一個瓶子到貨架', [(B, 'shelf')], False), ('杯子送門口，再說一次，杯子送門口', [(C, 'door')], False), ('想一下…把瓶子送到門口', [(B, 'door')], False)])
def test_not_decided_yet(task, pairs, undecided):
    w = read(task)
    assert (w.needed, w.undecided) == (pairs, undecided)


@pytest.mark.parametrize('task, later', [
    ('後天把瓶子送到門口', True), ('三點半送一個杯子到貨架', True), ('14:30 瓶子送門口', True), ('半小時後把杯子送到門口', True), ('每天早上送一個杯子去包裝區', True),
    ('要是杯子沒了就再送一個到貨架', True), ('貨架一空就補瓶子', True), ('等王先生來了再把杯子送到門口', True), ('改天再把瓶子送去貨架', True), ('下午把瓶子送到貨架', True),
    ('bring a cup to the door at 3 pm', True), ('if the shelf is empty, bring a cup', True),
    ('把瓶子送到門口', False), ('等一下再把瓶子送去門口', False), ('等瓶子送完再送杯子去貨架', False), ('中午前把杯子送到門口', False), ('九點以前送一個瓶子到貨架', False),
    ('快一點把杯子送到門口', False), ('如果可以，把杯子送到門口', False), ('可以的話瓶子送貨架', False), ('早點把杯子送到門口', False), ('早上好，把杯子送到門口', False),
    ('第一點，把杯子送到門口', False), ('杯子送貨架，送完就停在貨架', False), ('先送杯子去貨架，送完再送瓶子去門口', False), ('把杯子送到門口，謝謝', False),
    ('每次有人按鈴就送一個杯子到門口', True), ('有人來就送杯子到門口', True), ('每當瓶子用完就補一個到貨架', True), ('只要有人要就送杯子到門口', True), ('一看到有人就送瓶子到門口', True), ('他到了就送杯子到門口', True),
    ('門開了就把瓶子送去門口', True), ('燈亮就送瓶子到貨架', True), ('我喊你就送杯子過去門口', True), ('缺杯子就送一個去貨架', True),
    ('現在就送杯子到門口', False), ('杯子就送門口', False), ('杯子放門口就好', False), ('那就送杯子到門口', False), ('馬上就送瓶子去門口', False), ('瓶子就放貨架吧', False), ('一個就好，杯子送門口', False),
    ('杯子送到門口就可以了', False), ('杯子送到門口就送瓶子去貨架', False), ('只要一個杯子，送門口', False), ('送完杯子就送瓶子去貨架', False),
    ('瓶子放到貨架就回充電站', False), ('送瓶子到貨架就讓車子去充電站', False), ('車子到門口就送瓶子過去', True), ('客人到門口就送一個杯子', True)])
def test_for_later_or_under_a_condition(task, later):
    assert bool(wishes.not_now(task)) == later, wishes.not_now(task)


@pytest.mark.parametrize('task, brake', [
    ('停', True), ('停下來！', True), ('停！瓶子要掉了', True), ('車子先停一下', True), ('小心', True), ('等一下！', True), ('別動', True), ('stop', True), ('危險', True),
    ('快停，前面有人', True), ('等一下再把瓶子送去門口', False), ('把瓶子送到停車場', False), ('送完停在門口', False), ('不要停', False), ('為什麼停住了？', False), ('怎麼停了', False), ('為什麼不停！', True), ('停！怎麼會這樣', True), ('小心一點，把瓶子送到門口', False),
    ('把瓶子送到門口', False), ('等等杯子也要送貨架', False), ('第 2 張先別做', False), ('第 2 張等等再做', False), ('車子不用回來', False), ('車子不用動', True), ('手臂不准動', True), ('其他的都不用動', False), ('單子不用動', False), ('不用送了', False)])
def test_when_it_brakes(task, brake):
    assert wishes.brake(task, PLACES) == brake


@pytest.mark.parametrize('task, lines', [
    ('兩個杯子送門口，瓶子也一樣', ['要下單：杯子 → 門口，2 個', '要下單：瓶子 → 門口，2 個']), ('車子去貨架', ['要下單：車子 → 貨架']), ('停！', ['這是喊停']), ('你好', ['和下單無關，交給模型回答']),
    ('明天把瓶子送到門口', ['要等時間或條件（明天），不會下單', '要下單：瓶子 → 門口']), ('第 3 張取消', ['取消單子：第 3 張取消']),
    ('杯墊送到門口', ['手臂不會拿：杯墊']), ('把瓶子的蓋子送到貨架', ['手臂不會拿：蓋子']), ('送完杯子到門口，車子再回充電站', ['要下單：杯子 → 門口', '要下單：車子 → 充電站']), ('送二十個杯子到門口', ['數量不清楚（二十個），會先問，不會下單', '要下單：杯子 → 門口']), ('第 3 張取消，第 4 張先做', ['取消單子：第 3 張取消', '改順序：第 4 張先做']),
    ('第 3 張取消，改成杯子', ['改一張單：第 3 張取消，改成杯子']), ('杯子送門口，不對，是貨架', ['改口了，讀成：杯子送貨架', '要下單：杯子 → 貨架']), ('送杯子到門口還是貨架', ['要你選一個（門口還是貨架），會先問，不會下單'])])
def test_explained_to_people(task, lines):
    assert wishes.explain(task, PLACES) == lines


@pytest.mark.parametrize('task, meant', [
    ('杯子送到門口，不對，是貨架', '杯子送到貨架'), ('杯子送到門口，啊不是，貨架', '杯子送到貨架'), ('把杯子送到門口，說錯了，是瓶子', '把瓶子送到門口'), ('瓶子送貨架。不對不對，送包裝區', '瓶子送包裝區'),
    ('杯子送門口，瓶子送貨架，不對，瓶子送包裝區', '杯子送門口，瓶子送包裝區'), ('送兩個杯子到門口，不對，三個', '送三個杯子到門口'), ('第 3 張取消，不對，第 4 張', '第 4 張取消'), ('取消第 3 張，啊錯了，是第 5 張', '取消第 5 張'),
    ('杯子送到門口，不對，是貨架，瓶子也是', '杯子送到貨架，瓶子也是'), ('杯子送門口不對是貨架', '杯子送貨架'), ('杯子送到門口，不對，瓶子送到貨架', '瓶子送到貨架'),
    # nobody can say what is left
    ('杯子送到門口，不對', None), ('杯子送到門口，不對，等我想想', None), ('車子去門口，不對，兩個', None),
    # nothing is taken back
    ('杯子不是送到門口，是送到貨架', '='), ('不是，我要杯子送到門口', '='), ('不對，杯子送到門口', '='), ('數量不對', '='), ('是不是要送門口', '='), ('不是瓶子，是杯子要送到貨架', '='), ('說錯了，是貨架不是門口', '='),
    ('第 2 張送錯了，應該是貨架', '='), ('杯子送門口，不是送貨架', '='), ('為什麼不對', '=')])
def test_the_person_corrects_it_in_the_same_sentence(task, meant):
    assert wishes.settled(task, PLACES) == (task if meant == '=' else meant)


@pytest.mark.parametrize('task, choice', [
    ('送杯子到門口還是貨架好呢', '門口還是貨架'), ('要杯子還是瓶子', '杯子還是瓶子'), ('杯子要送門口還是送包裝區？', '門口還是送包裝區'), ('杯子還是送到門口好了', None), ('瓶子還是送貨架', None), ('杯子送到門口', None),
    ('第 3 張是送門口還是貨架？', None)])
def test_which_of_the_two(task, choice):
    assert wishes.open_choice(task, PLACES) == choice


@pytest.mark.parametrize('task, pairs', [
    ('杯子或瓶子送一個到門口', [(C, 'door'), (B, 'door')]), ('門口或貨架都可以，送一個杯子', [(C, 'door'), (C, 'shelf')])])
def test_one_of_them_is_enough(task, pairs):
    w = read(task)
    assert w.either and not w.needed and w.loose == [pairs] and w.missing([pairs[1]]) == [] and w.missing([]) == pairs[:1]


@pytest.mark.parametrize('task, words', [
    ('把瓶子裝滿水再送到門口', '裝滿水'), ('杯子洗一洗再送去門口', '洗一洗'), ('把瓶子丟掉', '丟掉'), ('瓶子打開以後送到門口', '打開'), ('瓶子送門口然後通知我', '通知我'), ('送到了跟我說', '跟我說'),
    ('把杯子送到門口', None), ('水杯送到門口', None), ('把洗好的杯子送到門口', None), ('把裝水的瓶子送到門口', None), ('倒數第二張取消', None), ('打開網頁看', None),
    ('送完這張就休息', '休息'), ('大家休息一下', '休息'), ('車子先回充電站休息', None), ('瓶子送去休息室', None)])
def test_work_that_nobody_here_can_do(task, words):
    assert wishes.other_work(task) == words


@pytest.mark.parametrize('task, unused', [
    ('昨天那張再做一次', ['昨天']), ('把瓶子橫著放送到門口', ['橫著放']), ('杯子用左手拿到門口', ['用左手']), ('送一個紅色的杯子到門口', ['紅色']), ('bring the cup to the door upside down', ['upside', 'down']),
    ('5 先做，再做 3', ['3']), ('杯子送門口，數量 3', ['數量', '3']), ('杯子 3 瓶子 2 送門口', ['2']), ('bring 2 cups to the door', []), ('取消 4', []), ('杯子 x3 送門口', []), ('第 2、4、5 張取消', []),
    ('我打錯了，是第 5 張取消', []), ('下班前把杯子送到門口就好', []), ('中午以前送一個瓶子到貨架', []),
    ('麻煩幫我把杯子送到門口，謝謝你', []), ('不好意思，可以請你送兩個瓶子到貨架嗎', []), ('第 3 張取消，第 5 張先做', []), ('老闆在門口，急著要一個杯子', []), ('please bring me the cup to the door', []),
    ('取消第 2 張，改送瓶子到包裝區', []), ('剛剛那張不要了', []), ('杯子送門口、瓶子送貨架，越快越好', []),
    ('等下客人來要用，先準備兩個杯子在門口', []), ('瓶子杯子各一，送貨架', []), ('第二張和第三張先做，其他照順序', []), ('put the bottle order first', []), ('車子先回充電站休息', []),
    ('杯子送到門口，送完回來拿瓶子去貨架', [])])
def test_words_nobody_has_used(task, unused):
    """What the rules do not know is shown to the person, whatever it is"""
    assert wishes.unused(task, PLACES) == unused


# ---------- from sentences put together of parts with a known meaning (2027-01-02): the combinations that went wrong
@pytest.mark.parametrize('task, pairs', [
    ('杯子送貨架好了', [(C, 'shelf')]), ('那瓶子送門口好了', [(B, 'door')]), ('包裝區送水杯好了', [(C, 'packing')]), ('杯子送好了', []), ('瓶子放貨架了', []), ('瓶子送到門口了', []), ('杯子已經送到門口好了', []),
    ('cup、瓶子送門口', [(C, 'door'), (B, 'door')]), ('瓶子、cup送貨架', [(B, 'shelf'), (C, 'shelf')]), ('杯子送door、shelf', [(C, 'door'), (C, 'shelf')]), ('cup2個送貨架', [(C, 'shelf')]),
    ('把瓶子拿到門口，可是要先空瓶子要一個，送貨架', [(B, 'shelf'), (B, 'door')])])
def test_combinations(task, pairs):
    assert read(words.tidy(task, PLACES)).needed == pairs


@pytest.mark.parametrize('task, n', [
    ('送三個水杯到貨架，接著水杯放到包裝區', {(C, 'shelf'): 3}), ('瓶子要2個，送包裝區；空瓶子送到貨架', {(B, 'packing'): 2}), ('瓶子2個送貨架，還有包裝區要瓶子跟杯子', {(B, 'shelf'): 2}),
    ('兩個杯子，送到門口', {(C, 'door'): 2}), ('要兩個杯子，杯子送到門口', {(C, 'door'): 2}), ('送兩個杯子到門口，貨架也一樣', {(C, 'door'): 2, (C, 'shelf'): 2}), ('送兩個杯子到門口，杯子也要送貨架，一樣兩個', {(C, 'door'): 2, (C, 'shelf'): 2}),
    ('先拿2個瓶子去貨架，接著瓶子、那個杯子送門口', {(B, 'shelf'): 2}), ('先拿2個瓶子去貨架，瓶子要送門口', {(B, 'shelf'): 2}), ('先包裝區要杯子再拿2 個瓶子去包裝區', {(B, 'packing'): 2}), ('先去充電站，再瓶子要兩個，送包裝區', {(B, 'packing'): 2}),
    ('杯子送貨架，水杯要2個，送包裝區', {(C, 'packing'): 2}),
    ('空瓶子兩個送門口，杯子也是', {(B, 'door'): 2, (C, 'door'): 2}), ('杯子兩個送門口，瓶子也一樣', {(B, 'door'): 2, (C, 'door'): 2}), ('門口要兩個瓶子，杯子也要一個', {(B, 'door'): 2}), ('貨架送三個瓶子，門口也送三個', {(B, 'shelf'): 3, (B, 'door'): 3}),
    # the same once more is one more, and the same said twice is not
    ('杯子送門口，再送一個杯子到門口', {(C, 'door'): 2}), ('兩個杯子送門口，然後再送一個杯子到門口', {(C, 'door'): 3}), ('杯子送門口，瓶子送貨架，另外再一個杯子送門口', {(C, 'door'): 2}), ('杯子送門口，杯子送門口喔', {}), ('杯子送到門口，門口要杯子', {})])
def test_amounts_in_several_clauses(task, n):
    w = read(words.tidy(task, PLACES))
    assert {k: v for k, v in w.count.items() if k in w.allowed} == n and not w.unclear, w


@pytest.mark.parametrize('said, count', [
    ('杯子2送門口', {(C, 'door'): 2}), ('杯子 2 送門口', {(C, 'door'): 2}), ('杯子2瓶子3送門口', {(C, 'door'): 2, (B, 'door'): 3}), ('杯子2，瓶子3，送門口', {(C, 'door'): 2, (B, 'door'): 3}),
    ('門口杯子2，貨架瓶子3', {(C, 'door'): 2, (B, 'shelf'): 3}), ('門口：杯子2、瓶子1', {(C, 'door'): 2}), ('門口 杯子 2 貨架 瓶子 3', {(C, 'door'): 2, (B, 'shelf'): 3}), ('送門口 杯子2 瓶子1', {(C, 'door'): 2}),
    ('cup2送door', {(C, 'door'): 2}), ('2杯子送門口', {(C, 'door'): 2}), ('門口要杯子兩個、瓶子三個', {(C, 'door'): 2, (B, 'door'): 3}), ('送杯子兩個、瓶子一個到門口，謝謝', {(C, 'door'): 2}), ('門口送杯子兩個、瓶子送貨架', {(C, 'door'): 2}), ('兩杯子送門口，三瓶子送貨架', {(C, 'door'): 2, (B, 'shelf'): 3}), ('瓶子10送貨架', {(B, 'shelf'): 10})])
def test_a_number_without_a_measure_word(said, count):
    """The way a list is typed"""
    w = read(words.tidy(said, PLACES))
    assert w.count == count and not w.unclear and not w.unknown and {t for t, _ in w.needed} == set(words.things_in(said))


@pytest.mark.parametrize('said', ['杯子1送門口，杯子2送貨架', '杯子 2 號取消', '瓶子 2 點送貨架', '杯子2-3個送門口', '門口 2 杯 3 瓶', '瓶子2樓有嗎', '取消杯子 3 張', '杯子 2個送門口', '杯子2.5個'])
def test_a_number_that_says_something_else(said):
    """Cup 1 and cup 2 may be their names"""
    assert words.tidy(said, PLACES) == said


def test_two_things_two_places_and_one_more():
    """Both ended with an error; found with sentences put together by a program"""
    w = wishes.read('杯子和瓶子送門口和貨架，再送杯子到門口', PLACES)
    assert w.unclear == '杯子' and w.loose
    assert wishes.read('送兩個，杯子和瓶子門口和貨架', PLACES).unclear


@pytest.mark.parametrize('said, tidied', [
    ('杯子送門口 瓶子送貨架', '杯子送門口，瓶子送貨架'), ('杯子送包裝區 回充電站', '杯子送包裝區，回充電站'), ('門口需要瓶子 cup要送貨架', '門口需要瓶子，cup 要送貨架'), ('瓶子送門口 車子回去充電', '瓶子送門口，車子回去充電'),
    ('杯子送門口 瓶子也是', '杯子送門口，瓶子也是'), ('貨架送三個瓶子 門口也送三個', '貨架送三個瓶子，門口也送三個'), ('杯子送門口 貨架那裡也要', '杯子送門口，貨架那裡也要'), ('送cup到door瓶子送貨架', '送 cup 到 door，瓶子送貨架'), ('第 2 張取消 瓶子送門口', '第 2 張取消，瓶子送門口'), ('第2張取消 第3張先做', '第2張取消，第3張先做'),
    ('杯子要兩個，送包裝區 門口也一樣', '杯子要兩個，送包裝區，門口也一樣'), ('杯子送到貨架那裡 瓶子要2個，送門口', '杯子送到貨架那裡，瓶子要2個，送門口'),
    ('第5張先送 取消單號 3', '第5張先送，取消單號 3'), ('先做單號 2 3 號不用送了', '先做單號 2，3 號不用送了'), ('單號 6取消 單號 4先送', '單號 6取消，單號 4先送'), ('第 3 張 先送 杯子 去 門口', '第 3 張 先送，杯子 去 門口'), ('取消第 3 張然後送瓶子到門口', '取消第 3 張然後送瓶子到門口'), ('取消 第 3 張 先送 第 4 張', '取消 第 3 張，先送 第 4 張'), ('最後那張刪掉 第3張先送', '最後那張刪掉，第3張先送'), ('杯子送貨架 把4 號取消', '杯子送貨架，把4 號取消'),
    ('先做第5張 第2到4張取消', '先做第5張，第2到4張取消'), ('第 4 張先做 5 號不用送了', '第 4 張先做，5 號不用送了'), ('早班的都不用送了 送瓶子到包裝區', '早班的都不用送了，送瓶子到包裝區'),
    ('第三張不用送了 把杯子拿到貨架', '第三張不用送了，把杯子拿到貨架'), ('取消第四張 把單號 3排最前面', '取消第四張，把單號 3排最前面'), ('第四張換成杯子 取消第 4 張', '第四張換成杯子，取消第 4 張'),
    ('把杯子去門口的那張取消 第2張優先', '把杯子去門口的那張取消，第2張優先'), ('所有杯子的單刪掉 送瓶子到包裝區的單取消', '所有杯子的單刪掉，送瓶子到包裝區的單取消'), ('把 第 3 張 取消 第 5 張 先做', '把 第 3 張 取消，第 5 張 先做'),
    # spaces between words, not between clauses
    ('取消 第 3 張 第 5 張', '取消 第 3 張 第 5 張'), ('把 第 3 張 取消', '把 第 3 張 取消'), ('取消 第 3 張 跟 第 5 張', '取消 第 3 張 跟 第 5 張'), ('第 3 張 改送 貨架', '第 3 張 改送 貨架'), ('第 3 張 第 5 張 取消', '第 3 張 第 5 張 取消'),
    ('取消 第 3 張 謝謝', '取消 第 3 張 謝謝'), ('第 3 張 比較急 先做', '第 3 張 比較急 先做'), ('麻煩 第 3 張 先做 好嗎', '麻煩 第 3 張 先做 好嗎'),
    ('把空瓶子拿到門口以前先cup拿去貨架', '把空瓶子拿到門口以前先 cup 拿去貨架'), ('瓶子送包裝區以前先2 個杯子送貨架', '瓶子送包裝區以前先2 個杯子送貨架'), ('杯子先送門口 瓶子送貨架', '杯子先送門口，瓶子送貨架'), ('杯子 送 門口 拿去 貨架', '杯子 送 門口 拿去 貨架'),
    ('杯子送貨架，最後門口要2個bottle', '杯子送貨架，最後門口要2個 bottle'), ('包裝區要cup跟bottle 那個杯子送到門口', '包裝區要 cup 跟 bottle，那個杯子送到門口'), ('水杯送到貨架 空瓶子要2 個，送門口', '水杯送到貨架，空瓶子要2 個，送門口'), ('杯子送門口兩個 瓶子送貨架', '杯子送門口兩個，瓶子送貨架'),
    ('杯子送2個到門口 門口、貨架各送一個空瓶子', '杯子送2個到門口，門口、貨架各送一個空瓶子'),
    ('先包裝區要杯子再拿2 個瓶子去包裝區', '先包裝區要杯子再拿2 個瓶子去包裝區'), ('先去充電站再cup去門口那邊', '先去充電站再 cup 去門口那邊'), ('送 杯子 到 門口 跟 貨架，瓶子 送 包裝區', '送 杯子 到 門口 跟 貨架，瓶子 送 包裝區'),
    ('把 杯子 送到 門口', '把 杯子 送到 門口'), ('把 杯子 送到 門口 瓶子 送到 貨架', '把 杯子 送到 門口，瓶子 送到 貨架'), ('送 杯子 到 門口 跟 貨架', '送 杯子 到 門口 跟 貨架'), ('杯子 瓶子 送 門口', '杯子 瓶子 送 門口'), ('送到 門口 兩個 杯子', '送到 門口 兩個 杯子'),
    ('杯子送門口 謝謝', '杯子送門口 謝謝'), ('送 2 個 杯子 到 門口', '送 2 個 杯子 到 門口'), ('第 2 張 改送 貨架', '第 2 張 改送 貨架'), ('take the cup to the door and the bottle to the shelf', 'take the cup to the door and the bottle to the shelf')])
def test_a_space_instead_of_a_comma(said, tidied):
    """「杯子送門口 瓶子送貨架」: many people type it like that"""
    assert words.tidy(said, PLACES) == tidied


# ---------- before any rule reads it
@pytest.mark.parametrize('said, tidied', [
    ('送cup到door', '送 cup 到 door'), ('第2張cancel', '第2張 cancel'), ('bottle送貨架ok', 'bottle 送貨架ok'), ('ok了，繼續', 'ok了，繼續'), ('送 cup 到 door', '送 cup 到 door'),
    ('送cup到VIP室', '送 cup 到VIP室'), ('送杯子到A區', '送杯子到A區'), ('送杯子到3F', '送杯子到3F'),
    ('麻烦把两个瓶子送到货架，谢谢', '麻煩把兩個瓶子送到貨架，謝謝'), ('第2张单别送了', '第2張單別送了'), ('放在茶几上', '放在茶几上'), ('杯子送到包裝區', '杯子送到包裝區')])
def test_tidy(said, tidied):
    """「VIP室」 is on the list of this site, and must still be found there"""
    assert words.tidy(said, (*PLACES, Place('vip', ('VIP室',), ('vip room',), 0.0, 0.0))) == tidied
