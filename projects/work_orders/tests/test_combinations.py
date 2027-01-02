"""Sentences put together from parts whose meaning is known. Lists written by hand leave out what nobody thinks of: 「杯子送門口，貨架也要」,
a space instead of a comma, 「送cup到門口」 and two errors in the program were found like this. The seeds are fixed, so a test always reads
the same sentences. To try others and see what is read wrongly:

    python3 tests/test_combinations.py SEED HOW_MANY
"""
import random
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[n] / folder) for n, folder in ((1, 'scripts'), (2, 'any_site/scripts'))]
import mentions  # noqa: E402
import wishes  # noqa: E402
import words  # noqa: E402
from site_data import Site  # noqa: E402

PLACES = tuple(Site('cell').places)
THINGS = {'cup': ['杯子', '杯子', '水杯', '那個杯子', 'cup'], 'bottle': ['瓶子', '瓶子', '那個瓶子', '空瓶子', 'bottle']}
SPOTS = {'door': ['門口', '門口', '門口那邊'], 'shelf': ['貨架', '貨架', '貨架那裡'], 'packing': ['包裝區', '包裝區', '包裝區那邊']}
HOW_MANY = {1: ['一個'], 2: ['兩個', '2 個', '2個'], 3: ['三個', '3 個']}
# {t} {u}: the two things, {p} {q}: two places, {n}: how many
ONE = ['{t}送{p}', '{t}送到{p}', '把{t}送到{p}', '把{t}拿到{p}', '幫我把{t}帶到{p}', '{t}要送{p}', '{t}拿去{p}', '{t}放到{p}', '送{t}到{p}', '{p}要{t}', '{p}需要{t}', '{t}去{p}', '{t}麻煩送{p}', '{p}送{t}', '{t}載到{p}']
SOME = ['送{n}{t}到{p}', '{p}要{n}{t}', '{n}{t}送{p}', '{t}{n}送{p}', '{t}送{n}到{p}', '{p}送{n}{t}', '{p}缺{n}{t}', '拿{n}{t}去{p}', '{t}要{n}，送{p}']
BOTH = ['{t}和{u}都送{p}', '{t}跟{u}一起送到{p}', '{t}、{u}送{p}', '{p}要{t}跟{u}', '把{t}和{u}送到{p}', '{t}還有{u}都拿到{p}']
TWO_PLACES = ['{t}送{p}和{q}', '{p}跟{q}都要{t}', '{p}、{q}各送一個{t}', '送{t}到{p}跟{q}']
THEN = ['，', '，', '，然後', '，再', '，接著', '，還有', '，最後', '；', '。', '，另外', '，順便', ' ', '，之後', '，送完再', '，做完再', '，送完之後', '，等送完再', '然後', '，接下來']
TO_THE_CHARGER = ['車子回充電站', '車子去充電站', '回充電站', '車子開回充電站', '讓車子回去充電']
URGENT = ['急件，', '很急！', '趕快', '急！', '快點，', '緊急：', '這個很急，']
BEFORE = ['麻煩', '請', '幫我', '不好意思，', '嗨，', '欸，', '那個，', '等等，']
AFTER = ['，謝謝', '喔', '吧', '，麻煩了', '，拜託', '！', '。', '好了', '就好', '，這樣']
CHARGER = (None, 'charger')
OTHER = {'cup': 'bottle', 'bottle': 'cup'}


def clause(r, kinds=(ONE, SOME, BOTH, TWO_PLACES)):
    """(text, [((thing, place), how many)], the list the pattern is from)"""
    kind = r.choices(kinds, [6, 4, 2, 1][:len(kinds)])[0]
    (p, q), t = r.sample(list(SPOTS), 2), r.choice(list(THINGS))
    n = r.choice([1, 2, 2, 3]) if kind is SOME else 1
    thing = r.choice([x for x in THINGS[t] if kind is not SOME or '那個' not in x])
    text = r.choice(kind).format(t=thing, u=r.choice(THINGS[OTHER[t]]), p=r.choice(SPOTS[p]), q=r.choice(SPOTS[q]), n=r.choice(HOW_MANY[n]))
    return text, [((t, p), n)] + [((OTHER[t], p), 1)] * (kind is BOTH) + [((t, q), 1)] * (kind is TWO_PLACES), kind


def new_orders(r):
    """(sentence, {(thing, place): how many} in the order in which it is to be done, urgent)"""
    while True:          # the same thing to the same place twice may mean one or two of them
        a, b, c = (clause(r) for _ in range(3))
        pairs = [pair for _, want, _ in (a, b, c) for pair, _ in want]
        if len(set(pairs)) == len(pairs):
            break
    shape = r.choice(['one', 'two', 'two', 'three', 'first', 'but first', 'before that', 'when it is there', 'charger', 'charger first', 'sorry, place', 'sorry, thing', 'there too', 'that too'])
    if shape in ('sorry, place', 'sorry, thing', 'there too', 'that too', 'when it is there'):
        a = clause(r, (ONE,) if 'too' not in shape else (ONE, SOME))
        (t, p), n = a[1][0]
        q, link = r.choice([x for x in SPOTS if x != p]), r.choice(['，', '，', ' ', '，然後', '，還有'])
        too = r.choice(['也要', '也是', '也一樣', '也要一樣的', f'也送{r.choice(HOW_MANY[n])}', f'也要{r.choice(HOW_MANY[n])}'])
    if shape in ('one', 'two', 'three'):
        text, want = a[0], a[1]
        for more in (b, c)[:('one', 'two', 'three').index(shape)]:
            text, want = text + r.choice(THEN) + more[0], want + more[1]
    elif shape == 'first':
        text, want = '先' + a[0] + r.choice(['，再', '，然後', '，接著', '，之後再', '再']) + b[0], a[1] + b[1]
    elif shape == 'but first':
        text, want = a[0] + r.choice(['，但是先', '，不過先', '，可是要先', '，先']) + b[0], b[1] + a[1]
    elif shape == 'before that':
        text, want = a[0] + r.choice(['之前先', '以前先', '之前，先', '前先']) + b[0], b[1] + a[1]
    elif shape == 'when it is there':
        while not a[0].endswith(tuple(x for names in SPOTS.values() for x in names)):
            a = clause(r, (ONE,))
        text, want = a[0] + r.choice(['後', '之後', '以後', '之後再', '後再', '後，', '之後，']) + r.choice(TO_THE_CHARGER), a[1] + [(CHARGER, 1)]
    elif shape == 'charger':
        text, want = a[0] + r.choice(THEN) + r.choice(TO_THE_CHARGER), a[1] + [(CHARGER, 1)]
    elif shape == 'charger first':
        text, want = r.choice(['車子先回充電站', '先回充電站', '先去充電站', '車子先去充電']) + r.choice(['，再', '，然後', '，之後', '再']) + a[0], [(CHARGER, 1)] + a[1]
    elif shape.startswith('sorry'):
        right = SPOTS[q][0] if shape == 'sorry, place' else THINGS[OTHER[t]][0]
        text, want = a[0] + r.choice(['，不對，是', '，說錯了，是', '，喔不是，是', '，錯了，應該是']) + right, [((t, q) if shape == 'sorry, place' else (OTHER[t], p), 1)]
    elif shape == 'there too':
        text, want = a[0] + link + SPOTS[q][0] + too, a[1] + [((t, q), n)]
    else:
        text, want = a[0] + link + THINGS[OTHER[t]][0] + too, a[1] + [((OTHER[t], p), n)]
    urgent = r.random() < 0.15
    return (r.choice(URGENT) if urgent else '') + (r.choice(BEFORE) if r.random() < 0.25 else '') + text + (r.choice(AFTER) if r.random() < 0.35 else ''), dict(want), urgent


def read_as_new_orders(said, want, urgent):
    """What is wrong with the reading, or None"""
    task = wishes.settled(words.tidy(said, PLACES), PLACES)
    if task is None or wishes.open_choice(task, PLACES) or mentions.mixed(task, PLACES) or wishes.not_now(task):
        return 'asks, or does nothing now'
    w = wishes.read(task, PLACES)
    if w.unclear or {pair: w.count.get(pair, 1) for pair in w.steps} != want or w.steps != list(want):
        return f'{w.steps} {w.count} {w.unclear}'
    if w.urgent != urgent or wishes.brake(task, PLACES) or mentions.meant(task, [], PLACES) or mentions.change(task, PLACES):
        return f'urgent: {w.urgent}, or taken for something else than an order'
    return wishes.unused(task, PLACES) or None


# ---------- about orders that are in the book
BOOK = [SimpleNamespace(id=n, thing=t, place=p, by=by, state='waiting', urgent=False, what='deliver') for n, t, p, by in (
    (2, 'bottle', 'door', '林'), (3, 'cup', 'packing', '早班'), (4, 'bottle', 'packing', '早班'), (5, 'cup', 'door', '林'), (6, 'bottle', 'shelf', '早班'), (7, 'cup', 'shelf', '王'))]
DIGIT = '零一二三四五六七八九'
CANCEL = ['{}取消', '{}不要了', '{}不用送了', '{}刪掉']
FIRST = ['{}先做', '{}排到最前面', '{}比較急，先做', '{}優先', '{}先送', '先做{}', '把{}排最前面']


def number(r, n):
    return r.choice([f'第 {n} 張', f'第{n}張', f'第{DIGIT[n]}張', f'{n} 號', f'第 {n} 號', f'第 {n} 張單', f'單號 {n}'])


def one(r):
    """(words for one order, [its number])"""
    o = r.choice(BOOK)
    t, p = THINGS[o.thing][0], SPOTS[o.place][0]
    return (number(r, o.id) if r.random() < 0.7 else r.choice([f'{t}送{p}那張', f'{t}去{p}的那張', f'{p}的{t}那張', f'送{t}到{p}的單'])), [o.id]


def several(r):
    """(words for several orders, their numbers)"""
    a, b = sorted(r.sample(range(2, 8), 2))
    o = r.choice(BOOK)
    t, p = THINGS[o.thing][0], SPOTS[o.place][0]
    return r.choice([
        (r.choice([f'第 {a}、{b} 張', f'第 {a} 張和第 {b} 張', f'第{a}張跟第{b}張', f'{a} 號和 {b} 號', f'第{DIGIT[a]}張、第{DIGIT[b]}張']), [a, b]),
        (r.choice([f'第 {a} 到第 {b} 張', f'第 {a} 張到第 {b} 張', f'第{a}到{b}張', f'{a} 號到 {b} 號', f'第 {a}~{b} 張']), list(range(a, b + 1))),
        (r.choice([f'{t}的單全部', f'所有{t}的單', f'{t}的都']), [x.id for x in BOOK if x.thing == o.thing]),
        (r.choice([f'去{p}的都', f'{p}的單全部', f'送{p}的都', f'往{p}的單都']), [x.id for x in BOOK if x.place == o.place]),
        (r.choice([f'{o.by}的單全部', f'{o.by}下的都', f'{o.by}的都']), [x.id for x in BOOK if x.by == o.by])])


def about_the_book(r):
    """(sentence, {'cancel': [numbers], 'first': [numbers]})"""
    text, want = '', {}
    for kind in r.choice([['cancel'], ['cancel'], ['first'], ['cancel', 'first'], ['first', 'cancel'], ['cancel', 'cancel']]):
        for _ in range(50):
            said, numbers = several(r) if kind == 'cancel' and not text and r.random() < 0.5 else one(r)
            if not {*numbers} & {n for v in want.values() for n in v}:
                break
        else:
            return about_the_book(r)
        text += (r.choice(['，', '，', '，然後', ' ', '。', '；', '，再', '，還有', '，順便']) if text else '') + r.choice(CANCEL if kind == 'cancel' else FIRST).format(said)
        want[kind] = want.get(kind, []) + numbers
    return (r.choice(['請', '麻煩', '幫我', '不好意思，']) if r.random() < 0.2 else '') + text + (r.choice(['，謝謝', '吧', '喔', '，麻煩了', '好了', '。']) if r.random() < 0.3 else ''), want


def read_as_about_the_book(said, want):
    task, got = words.tidy(said, PLACES), {}
    for kind, m in mentions.meant(task, BOOK, PLACES, '林'):
        got[kind] = got.get(kind, []) + ([o.id for o in m.orders] if m.clear else ['?'])
    if {k: sorted(map(str, v)) for k, v in got.items()} != {k: sorted(map(str, v)) for k, v in want.items()}:
        return str(got)
    return 'a new order' if wishes.read(task, PLACES).needed else None


def read_wrongly(seed, how_many):
    """[(sentence, what it should be, what is wrong)]"""
    r, out = random.Random(seed), []
    for _ in range(how_many):
        for make, read in ((new_orders, read_as_new_orders), (about_the_book, read_as_about_the_book)):
            said, *want = make(r)
            why = read(said, *want)
            out += [(said, want, why)] if why else []
    return out


@pytest.mark.parametrize('seed', [1, 2, 3])
def test_every_combination_is_read_as_it_was_meant(seed):
    wrong = read_wrongly(seed, 150)
    assert not wrong, '\n'.join(f'{said}  {why}' for said, _, why in wrong)


def test_no_mixture_of_words_ends_with_an_error():
    """Halves of sentences, joined at random: what they mean does not matter, only that the program goes on"""
    r = random.Random(4)
    glue = ['杯子和瓶子', '門口和貨架', '再', '兩個', '各', '也', '第 2 張', '、', ' ', '，', '取消', '改', '不是', '還是', '先', '的', '十', '第', '，不對', '除了', '以外', '']
    for _ in range(600):
        said = ''
        for _ in range(r.choice([1, 2, 3])):
            text = r.choice([new_orders, about_the_book])(r)[0]
            a, b = sorted(r.randrange(len(text) + 1) for _ in range(2))
            said += text[a:b] + r.choice(glue)
        wishes.explain(said, PLACES)
        for task in (said, words.tidy(said, PLACES)):
            wishes.read(task, PLACES), wishes.unused(task, PLACES), mentions.meant(task, BOOK, PLACES, '林'), mentions.again(task, BOOK, PLACES, '林')


if __name__ == '__main__':
    found = read_wrongly(int(sys.argv[1]), int(sys.argv[2]))
    print(f'{len(found)} of {2 * int(sys.argv[2])} sentences are read wrongly', Counter(why for *_, why in found).most_common(3) if found else '')
    for said, want, why in found[:40]:
        print('  ', said, want, '→', why)
