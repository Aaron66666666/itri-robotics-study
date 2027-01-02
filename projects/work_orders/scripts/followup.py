"""A short sentence that only means something after what the desk has just said: 「要取消哪一張？」「第 2 張」, 「收到 1 張：第 7 張 杯子 → 門口。」「不對，是貨架」

Here it becomes a whole sentence, 「第 2 張取消」, which is then read, compared and written down like any other: an answer is no way around
the checks. Whatever says more than an answer does, 「瓶子送門口」, stays a sentence of its own, and the question is forgotten.

A question is a function: the answer goes in, the whole sentence comes out, or Back when the desk has to ask once more, or None when these
words do not answer it.
"""
import re
import time
from typing import NamedTuple

import mentions
import wishes
from words import CARRY, MEASURE, NUMBER, THING, number, things_in
from robot_agent.arm_tools import OBJECTS
from robot_agent.vehicle_tools import _named

SECONDS = 120                # later than that nobody remembers what was asked
LEFT_IT = '好，這個就不做，單子維持原樣。'
WHAT_IS_WRONG = '哪裡不對？請說對的，例如「貨架」或「瓶子」，或說「取消」。'
AROUND = r'^(?:(?:那就?|就|嗯|喔|啊|請|麻煩)[\s，,]*)+|(?:好了|就好|就行|吧|啊|喔|啦|呀|囉|謝謝|[\s，,。.！!~])+$'
NEVER_MIND = r'算了|不[用必]了?|沒事了?|免了|都不是|先不要了?|不(?:取消|改|送|排|下單)了?|never\s*mind|forget\s*it'
NEITHER = r'都?不要了?|取消'                       # to 「要先做哪一張？」, but not to 「要取消哪一張？」
YES = r'(?:對|是|嗯|好|沒錯|正確|可以|行|要|就是(?:這樣|這個|它)?|沒問題|yes|yeah|ok|okay|right|correct|sure)(?:的|啊|呀|喔|啦|吧)?'
TAKE_IT_BACK = r'(?:(?:算了|都?不要了?|都?不[用必]了?|(?:不用|別|不)送了?|取消|刪掉|免了)(?:吧|啦|喔)?[\s，,。.！!]*)+(?:謝謝)?'          # right after the order was written down
NOT_RIGHT = (r'(?:(?:啊|喔|欸|哎呀?|呃|抱歉|不好意思|(?:不對)+|不是|[說講打弄寫點按]?錯了?|我(?:的意思)?是(?:說|指)?)(?:啦|喔|了|啊)*[\s，,。.、！!]*)+'
             r'(?:(?:應該|其實|我要|要|改|是|送|拿|到|去|成)\s*)*')
A_PLACE = r'[樓室區房廳間站台桌櫃門口架邊處部科課線廠庫梯院]$'          # 「三樓」 is meant as a place, 「不知道」 is not


class Back(NamedTuple):
    """What the desk says instead of carrying something out, and what it asks with that"""
    text: str
    questions: list


class Asked(NamedTuple):
    """What the desk has asked one person, or has read back"""
    at: float
    said: str                # the sentence it was about
    questions: list
    leave: str               # words for 「never mind」. 「都不要」 to 「要取消哪一張？」 is an answer, and after 「收到 1 張」 they take it back

    def whole(self, answer):
        """The sentence the person means, Back, or None when this is a new sentence"""
        if time.monotonic() - self.at > SECONDS:
            return None
        if self.leave and re.fullmatch(rf'(?:(?:{self.leave})(?:吧|啦|喔)?[\s，,。.！!]*)+', answer.strip(), re.I):
            return Back(LEFT_IT, [])
        found = [whole for q in self.questions if (whole := q(answer))]
        return found[0] if found and all(x == found[0] for x in found) else None


def _bare(answer):
    return re.sub(AROUND, '', answer.strip(), flags=re.I)


def _commands(answer, places):
    """What these words want done with orders, whatever was asked: {cancel, first, change, ask}"""
    return ({kind for kind, _ in mentions.parts(answer, (), places)} | ({'change'} if mentions.change(answer, places) else set())
            | ({'ask'} if mentions.asks(answer) or re.search(rf'[?？嗎]|{wishes.ASKS}', answer, re.I) else set()))


def _names(text, places):
    """{thing or place id: the words for it}"""
    return {**{things_in(m.group(0))[0]: m.group(0) for m in re.finditer(THING, text, re.I)}, **{pid: text[start:end] for start, end, pid in _named(text, places)}}


def which_order(kind, listed, places, by, whole):
    """「第 2 張」, 「2」, 「門口那張」, 「都取消」. kind: cancel | first | change, whole: 「第 2、4 張」 → the sentence"""
    def complete(answer):
        words, w = _bare(answer), wishes.read(answer, places)
        if _commands(words, places) - {kind} or w.needed or w.loose or w.drives:
            return None
        if n := re.fullmatch(rf'(?:第|#|no\.?|number)?\s*({NUMBER})\s*[號張]?', words, re.I):
            found = [o for o in listed if o.id == number(n.group(1))]
        else:
            meant = mentions.which(words, listed, places, by=by)
            found = meant.orders if meant.clear and (mentions.says_which(words, listed, places) or re.search(mentions.ALL, words, re.I)) else []
        return whole(f'第 {"、".join(str(o.id) for o in found)} 張') if found and (kind != 'change' or len(found) == 1) else None
    return complete


def one_of(sentence, choice, places):
    """「門口」 to 「門口還是貨架」: the sentence with this one only"""
    def complete(answer):
        options, said = _names(choice, places), _names(answer, places)
        if _commands(answer, places) or set(said) - set(options):
            return None
        keep = options if not said and re.search(r'都|兩[個邊種樣]|\bboth\b', answer, re.I) else said
        return sentence.replace(choice, '和'.join(options[k] for k in keep), 1) if len(said) == 1 or keep is options else None
    return complete


def how_many(sentence, vague):
    """「兩個」 to 「送幾個杯子到門口」"""
    def complete(answer):
        m = re.fullmatch(rf'(?P<each>各|每[個種樣])?\s*(?:要|[{CARRY}]|就|共|總共|一共)*\s*(?P<n>{NUMBER})\s*[{MEASURE}]?', _bare(answer), re.I)
        return sentence.replace(vague, f'{"各" if m["each"] else ""}{number(m["n"])} 個', 1) if m and number(m['n']) and vague in sentence else None
    return complete


def where(things, places, urgent=False):
    """「門口」 to 「杯子要送到哪裡？」. things: 「2 個杯子和瓶子」"""
    def complete(answer):
        words = _bare(answer)
        spot = re.sub(rf'^(?:[{CARRY}]|放|到|去|往|給|在)+\s*', '', words)
        known = _named(spot, places)
        if things_in(answer) or re.search(wishes.ITSELF, answer) or _commands(answer, places) or not (known or len(spot) < 9 and (spot != words or re.search(A_PLACE, spot))):
            return None
        return f'{"急件，" if urgent else ""}{things}送到{spot}' if spot else None
    return complete


def what(spots, places, urgent=False):
    """「瓶子」 to 「要送什麼到貨架？」"""
    def complete(answer):
        words = re.sub(rf'^(?:[{CARRY}]|要)+\s*', '', _bare(answer))
        if not things_in(words) or _named(answer, places) or re.search(wishes.ITSELF, answer) or _commands(answer, places):
            return None
        return f'{"急件，" if urgent else ""}{words}送到{"和".join(spots)}'
    return complete


def corrected(orders, places, which_one, plain=False):
    """「不對，是貨架」 right after 「收到 1 張：第 7 張 杯子 → 門口。」. which_one(orders, words): the question, when it may be about more than one
    of them; plain: 「不對」 alone was said before, so this is what is right"""
    place = {p.id: p.zh[0] for p in places}

    def numbers(found):
        return f'第 {"、".join(str(o.id) for o in found)} 張' + ('車子' if not found[0].thing else '')

    def become(found, thing=None, spot=None):
        """「第 7 張改送貨架」. None when it is that already"""
        found = [o for o in found if (thing or o.thing, spot or o.place) != (o.thing, o.place)]
        words = f'改成{OBJECTS[thing][2][0]}' if thing else f'改{"送" if found and found[0].thing else "去"}{place[spot]}'
        if len({(o.thing, o.place) for o in found}) > 1:
            return Back(*which_one(found, words))
        return numbers(found) + words if found else None

    def complete(answer):
        if re.fullmatch(TAKE_IT_BACK, answer.strip()):
            return numbers(orders) + '取消'
        m = re.match('' if plain else NOT_RIGHT, answer.strip())
        if not m or re.search('[?？嗎]', answer):
            return None
        rest = _bare(answer.strip()[m.end():])
        if not rest:
            return None if plain else Back(WHAT_IS_WRONG, [corrected(orders, places, which_one, plain=True)])
        said = mentions.change(answer, places)                                    # 「不是門口，是貨架」
        if said and said[0].startswith('剛剛'):
            rest = said[1][1:]
        things, spots = things_in(rest), list(dict.fromkeys(pid for _, _, pid in _named(rest, places)))
        if _commands(rest, places) - {'change'} or len(things) > 1 or len(spots) > 1 or mentions.numbers(rest)[0]:
            return None
        if things and spots:
            same_thing, same_place = [o for o in orders if o.thing == things[0]], [o for o in orders if o.place == spots[0]]
            if same_place and (not same_thing or re.search('的(?:應該)?是', rest)):          # 「送門口的是瓶子」
                return become(same_place, thing=things[0])
            if same_thing:
                return become(same_thing, spot=spots[0])
            return f'{numbers(orders)}取消改送{OBJECTS[things[0]][2][0]}到{place[spots[0]]}' if len(orders) == 1 else None
        if things or spots:
            return become([o for o in orders if o.thing or not things], thing=things[0] if things else None, spot=spots[0] if spots else None)
        n, o = re.fullmatch(rf'({NUMBER})\s*[{MEASURE}]?', rest, re.I), orders[0]
        if n and o.thing and len({(x.thing, x.place) for x in orders}) == 1 and number(n.group(1)) != len(orders):          # 「不對，要兩個」
            n = number(n.group(1))
            return f'再送 {n - len(orders)} 個{OBJECTS[o.thing][2][0]}到{place[o.place]}' if n > len(orders) else numbers(orders[n:]) + '取消'
        return None
    return complete


def offered(sentence):
    """「對」 to 「如果是要「瓶子送到貨架」…」"""
    return lambda answer: sentence if re.fullmatch(rf'(?:{YES}[\s，,。.！!]*)+', answer.strip(), re.I) else None
