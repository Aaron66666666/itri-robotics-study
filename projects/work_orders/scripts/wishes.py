#!/usr/bin/env python3
"""What a sentence says about things and places, by its words alone. Needs neither the model nor ROS.

The model decides what to do; this is what its decisions are compared with (desk.py):
  settled()        what is left when somebody corrects it in the same breath: 「送門口，不對，是貨架」
  open_choice()    「門口還是貨架」, which the person has to decide
  read()           which thing is wanted at which place, how many, how soon, and names that nobody here knows
  not_now()        is it for later or under a condition, which nobody here can do yet
  brake()          is it a stop, said while the machines work
  other_work()     work that nobody here can do: 「裝滿水」
  unused()         words that no rule has used, so that nothing is left out without a word: 「昨天」
What a sentence says about orders that are in the book already is in mentions.py.

  wishes.py 「杯子送門口，瓶子也一樣」 ...        shows how sentences are read
"""
import re
import sys
from pathlib import Path
from typing import NamedTuple

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / 'projects/arm_vehicle/scripts'), str(REPO / 'ai-agent')]
import mentions  # noqa: E402
from words import CARRY, MEASURE, NUMBER, STRUCK_OUT, THING, U, URGENT, names_of, number, things_in, tidy, turned_round  # noqa: E402
from arm_numbers import ARM  # noqa: E402
from carry_tools import already, wants_it_back  # noqa: E402
from robot_agent.arm_tools import OBJECTS  # noqa: E402
from robot_agent import vehicle_tools  # noqa: E402
from robot_agent.vehicle_tools import CLAUSE, GO, QUESTION, STOP, _named, one_is_enough  # noqa: E402

MOST = 10                     # of one thing at one place in one sentence
# ---- what is ruled out, asked, or not for now
NOT = r'(?<!要)不要|(?<![分特各個])別(?!人|的)|(?<!用)不用|不必|(?<!需)不需要|先不|暫時不|不准|(?<!可)不可以|(?<!是)不是|免了|沒有?人(?:[要需拿領收]|來)|(?:放|留)著(?!的)|放(?:一旁|一邊|旁邊)(?!的)|\b(?:not|don.?t|never|no need)\b'
ASKS = QUESTION + r'|了\s*(?:嗎|沒)|(?<![那這好])幾[個張件]|誰|有沒有|要不要|該不該|需不需要|[什甚]麼時候|何時|幾點(?!心)|會(?![議不])[^，。；]*嗎'          # 「它會去門口嗎」
TO_KNOW = (rf'是否(?!可以|能|方便|願意)|[什甚]麼|為何|怎麼|[幹做]嘛|幾[次趟回]了|[去到來]過(?![去來])|是[去到在回送往要][^，。；]*還是|(?:{THING}|[張個])呢\s*$|[{CARRY}做到好完].{{0,6}}沒有?\s*$')          # not in ASKS: 「為什麼不停！」 has to brake
WISH = rf'[{CARRY}要給缺補放擺來等換去到備留弄丟擱取找買請幫想讓叫派把將多再各每該得]|需|麻煩|安排|希望|至少'          # without one of these words nothing is wanted
TELLS = rf'^(?:\s*還有)?(?!\s*還有)(?!.*(?:{WISH})).*(?:在|有|剩|沒|滿|(?<!不)夠)'          # 「貨架上有兩個杯子」, 「杯子在貨架上」, 「貨架瓶子還夠」: how it is
OFF = r'卸|歸位|清空|還給|歸還|[拿送載搬收帶取]回|[拿搬取]下|車子?上.*收[起好]|(?:[到回]|(?<=[放擺拿送搬移])去)\S{0,3}桌(?!子?旁?邊)|\b(?:back|off|unload|table)\b'          # 「拿回來」. 「在桌上」 alone only says where something is
MYSELF = rf'我們?(?:自己|待會兒?|等一下|等等|等會兒?|晚點|之後|會)+\s*要?\s*[來去]?\s*(?:[把將][^，。；]{{1,8}})?[{CARRY}]'          # 「我等一下要送去門口」
WAS = rf'{MYSELF}|[{CARRY}放擺補移交](?:了(?=\s*[^吧啦喔啊呀\s])|過(?![去來]))|(?<!車子)(?<!車)(?<!手臂)(?<!機器人)(?<!它)自己\s*[來會去要]?\s*[{CARRY}]'          # 「昨天送了兩個杯子到門口」, 「瓶子我自己拿到門口」
JUST_SAYS = (r'卻|寫[著說]|(?<![沒還])有[去到回](?!.*的)|看不[到見]|沒有?[看見找]|^\W*(?:車子?|它|機器人|自走車|手臂)[啊呀]?\s*(?:現在|目前|正)\s*(?:就|正)?(?:要|會|準備|往)|還在|還[停留放擺]在|[停留放擺]在了|被(?!子)|(?<![讓請叫])我(?:來|先|就|會)*幫[你它]|我們?(?:會|等一下|等會兒?|待會兒?|晚點|之後)+(?:吩咐|交代|告訴|通知|[跟和][你它]說)|(?<![幫給替])我們?(?:會|先|來|去|再|等一下)*[把將](?!車|它)|還沒有?\s*$|應該[^，。；]*了\s*$|原來|本來|一直|正[在要等]|已經|剛剛?(?!剛|好|那|的|這|說|講|下|點|叫|要的|一樣)|剛才(?!那|的|說|講|這|一樣)|昨天|好像|似乎|可能|聽說|看來|懷疑|(?:現在|目前)(?=停|留|待|位|[放擺卡]在)|狀[態況]|^之前(?!先)|[多少]了(?=\s*[一二兩三四五\d])|'
             rf'沒有?\s*(?:回|去|到|來|停|開|動|被|在|[{CARRY}])')          # 「手臂正在把杯子送到門口」, 「還沒有回充電站」
PEOPLE = r'(?<!機器)人|[我他她]|老闆|主管|經理|同事|客'
TO_THE_ARM = r'(?:[去回到往來開停靠在給放送]|接近|下一站|目的地)\s*是?(?:ARM)|^\W*(?:ARM)(?:[那這]?[邊裡]|旁邊?|前面?)?\s*(?:[去來停等]|過[去來]|待命|\W*$)|\b(?:to|at)\b'          # where the vehicle may be sent, and the one who works there
STANDS = r'(?:車子?|它|機器人)(?:.{0,6}(?:停|留|待)[在到]|(?:現在|目前|還|就|一直|都)*在)'          # 「車子停在充電站」: is it there, or shall it go there? 「停在門口」 is a wish
UNDECIDED = r'再想|想想|考慮|[還尚]沒(?:決定|想好|確定)|[還尚]未(?:決定|確定)|不確定|再說(?!一)|再看看|\b(?:not sure|think about it|undecided)\b'
SAME = r'也|一樣|同樣|\b(?:too|also|as well)\b'
AND = r'和|跟|與|及|、|還有|\band\b'
FROM = r'(?:從|離開|\bfrom\s+(?:the\s+)?)$'
THAT_ONE = r'(?:上面?|裡面?|那邊|這邊|那裡|這裡|旁邊)?\s*[那這][個支]'
WHAT_KIND = r'(?:[^，。；\s]{0,4}的|[空大小新舊髒破紅藍綠黃黑白]{1,2}色?)?\s*'
FROM_THERE = rf'(?:(?:上|裡面?|那邊|這邊|那裡|這裡|旁邊)?的|{THAT_ONE})\s*{WHAT_KIND}'          # 「貨架上的瓶子」, 「貨架那個瓶子」: nobody can pick it up there
TO_IT = r'[去到往給送遞]\s*$'                       # before the name of a place: 「送門口那個杯子」
TAKES = rf'(?:[拿搬收領撿載還]|取(?!消))(?![到去往]|給(?!我))|[{CARRY}]到\s*(?:手臂)?桌|放回|[帶運].{{0,3}}來|給\s*我'          # 「門口的杯子拿來」
TAKES_IT = r'(?:[拿搬收領撿載帶]|取(?!消))[^，。；]{0,4}(?:回|過)?來|去\s*(?:[拿收撿領]|取(?!消))|收\s*(?:回|一[下收])'          # 「杯子在門口，幫我拿來」
RUN_OUT = r'(?:沒有?|沒剩)(?!人)[^，。]{0,8}了$|用[完光]|[拿喝]光|不夠|不足|快沒|空了|\b(?:out of|ran out|no more)\b'          # 「貨架沒有瓶子了」
EVERYTHING = r'(?:東西|物品)\s*(?:都|全部|通通|統統|全)|(?:全部|所有)的?\s*(?:東西|物品)|兩[種樣](?:東西)?'
THIS_FIRST = r'先(?!生|前|不|別)'          # 「瓶子送貨架，杯子先送門口」: the cup comes first
DONE = rf'^(?!.*(?:該|可以|要|能|就好|就行)).*(?<!好)了$|(?:[{CARRY}做弄]|已.*)好了$|[{CARRY}]到了'          # 「瓶子送到門口了」, not 「瓶子該送到門口了」 or 「瓶子送門口好了」
ONE_MORE = r'再|然後|接著|另外|還要|多|又|\bthen\b'          # 「杯子送門口，再送一個杯子到門口」 makes two, 「杯子送門口，門口要杯子」 one
FETCH = rf'[{CARRY}收搬取]\s*回'                       # 「把門口的杯子收回來」
WHAT = rf'(?:{THING}(?:\s*[和跟與及、]\s*{THING})*|[那這]一?[張個些]|第\s*{NUMBER}\s*[張號]|全部)'
WHEN_DONE = (rf'(?![{CARRY}]完了?\s*{THING}\s*到)(?:等到?)?(?:{WHAT})?\s*(?:都|先|全部)?\s*(?:[{CARRY}做弄]完了?|[{CARRY}]到了)\s*(?:{WHAT})?\s*(?:之後|以後|後)?\s*(?:回[來去])?\s*[，,]?\s*'
             rf'(?:就|再|才|然後)?\s*(?=[{CARRY}回去到]|車)')          # 「送完杯子再送瓶子去門口」, 「送完就回充電站」: says when, not what
OF_IT = r'^(?:上面|上|裡面|裡|那邊|這邊|那裡|旁邊?|附近|隔壁|對面|前面|後面)?的(?!.{0,2}[人話])'          # 「貨架上的瓶子」, 「包裝區旁邊的貨架」: where it is, not where it goes
IS_FOR = rf'是\s*(?:應該|得)?要?\s*.{{0,8}}[{CARRY}]\s*(?:過|回)?\s*[到去給往]\s*$'          # 「這個杯子是要送到門口的」: here 的 only ends the sentence
# ---- a name behind 到, 去 ... that is on no list, and words that only look like one
AN_OLD_ONE = rf'[那這](?:一|{NUMBER})?[張筆單](?!桌|椅|床)|第\s*{NUMBER}\s*[張號單筆]|(?<!新)的單(?!子簿)|的\s*都\s*(?:不|別|取消|刪|撤)|{STRUCK_OUT}'          # 「瓶子去包裝區那張」 speaks about an order that exists
GOAL = r'(?:送到|送去|拿到|拿去|載到|載去|帶到|帶去|搬到|搬去|放到|去到|到|去|給|往)\s*([^，。；;！!？?、\s到去給往的了](?:[^，。；;！!？?、到去給往的了]{0,8}[^，。；;！!？?、\s到去給往的了])?)$'
NOT_A_PLACE = r'[^，。；]{0,4}(?:老闆|主管|經理|同事|客[人戶]|先生|小姐|太太|老師|師傅|警衛|組長|班長)\s*$|哪|檢查|確認|看|巡|清|打掃|維修|修|整理|收拾|處理|休息(?![區室站])|吃|喝|買|[上下][班課]|開會|就[好行]|[過回出上下進]?[去來]|這[裡邊]|那[裡邊]|[他她你我它]們?|一下|一趟|吧|好|謝謝|麻煩|[那這]?一?[台輛]?車[子上]?|車上|桌|人'
EN_GOAL = r'\bto (?:the |a )?([a-z][a-z ]{2,20})$'
ITSELF = r'車|[帶載]著?(?:我|他|她|你|人|客|路|大家|手臂)'           # the vehicle is what goes: 「車子送去充電站」
A_PERSON = rf'(?<![幫叫讓給帶載請])(?:我們?|他們?|她們?|老闆|主管|經理|同事|客[人戶]|師傅|(?<!機器)(?<!客)人員?)(?:(?!你|車|請|麻煩|叫|讓|派|好了|[{CARRY}]|{THING})[^，。；]){{0,6}}?(?:過去|前往|[去到回在])'          # 「我先去門口等」
FETCHED_THERE = (rf'(?:[去到從來]|在)\s*(?:PLACE)(?:[那這][邊裡]?)?\s*(?:先|再|幫我|給我|順便|[去來])*\s*(?:(?:[拿搬收領撿載]|取(?!消))(?![去到給])[^，。；]{{0,6}}{THING}|'
                 rf'[把將][^，。；]{{0,6}}{THING}[^，。；]{{0,4}}[{CARRY}取收領撿]\s*(?:過來|回|來|走|出來|下來|上車|[到去往給]))')          # 「去貨架拿一個瓶子來」, 「去貨架把瓶子搬過來」: there is no arm
TO_SOMEBODY = r'給\s*(?!我)|[送交遞]\s*(?:到|給)?\s*(?:那[個位]|這[個位])?\s*(?:老闆|主管|經理|同事|客)'          # 「去門口把杯子送給客人」
HAS_ONE = rf'(?:那邊|這邊|上面?|裡面?)?\s*還?有(?:(?!人|客|要|需|缺)[^，。；]){{0,8}}{THING}[^，。；]*(?:[{CARRY}放移]|去|到)'          # 「門口有兩個杯子要拿去貨架」
ABOUT_IT = r'蓋子?|標籤|吸管|把手|提把|盒子?|箱子?|架子?|墊子?|碎片|照片|圖片|資料|位置|狀[況態]|情況|數量|顏色|大小|樣子|重量'          # 「杯子的蓋子」 is no cup
PUT_AWAY = r'收[起好]|[放擺排]好|[放擺排][得好]?整齊'          # 「杯子收起來」
TO_THE_VEHICLE = r'^\W*(?:請|麻煩|喂|嘿)?\s*(?:自走車|車子?|機器人)\s*[啊呀喔欸嘿]*\s*[，,]'          # 「車子啊，請你去門口拿單子」
PICKS_UP = r'[去到來]\s*(?:PLACE)(?:[那這][邊裡]?)?\s*[^，。；]{0,5}?(?:[拿領收接]|取(?!消))(?![到去給往])'          # what it goes there for
WITH_THEM = r'(?:車|它|機器人|你).{0,6}[來去開跟等]|跟|一起|陪|過[來去]|來接|來找'                      # 「老闆要去門口，請車子跟著去」
COUNTED = r'(?:這|那|哪|幾|各|每|[一兩二三四五六七八九十]|\d)+\s*[個些樣件台臺張箱包盒支袋份組罐條本輛碗盤雙杯瓶把塊片捲批]?'
FILLER = (rf'[{CARRY}做弄]完|回[來去]|' r'不過|但是?|可是|隨便|隨意|任意|任何|(?:慢慢|小心|輕輕|好好|穩穩|安全|仔細|平穩)(?:一點|點|的|地)?|桌[子]?上|[改換](?:成|為)?|其他|其餘|剩下|別的|再來?|然後|接著|接下來|最後|之後|以後|完|也|都|一起|一樣|同樣|先|後|請|幫忙?|麻煩|順便|另外|還有|還要|要|想|可以|能|該|應該|就|把|將|[我你他她它]們?|'
          r'這|那|些|個|東西|貨(?!架)|全部|所有|新|馬上|立刻|立即|趕快|趕緊|[盡儘]快|快?一?點|一下|等|待會兒?|有空|時候?|的|了|好|現在|剛剛|今天|急件?|過[去來]|直接|繼續|不|\s')
IN_TIME = rf'(?:在)?(?:{NUMBER}|半)\s*[個點]?半?(?:分鐘?|小時|鐘頭|點鐘?)?\s*[之以]?[內前]|(?:[上下]班|中午|傍晚|晚上|天黑)\s*[之以]?前'          # 「五分鐘內」: now is in time
IN_NO_HURRY = r'不急|不用急|別急|不趕|不用趕|慢慢|有空(?!瓶|杯)|\b(?:no hurry|no rush)\b'


# ---- for later, or only if: the desk writes an order down now or not at all
CLOCK = r'(?:\d{1,2}|(?<![第快早晚慢多少大小有差])[一二兩三四五六七八九十]{1,3})\s*點(?![心點])|\d{1,2}[:：]\d{2}'
LATER = (rf'[明後]天|明[早晚]|今晚|改天|每[天日週周次當逢]|每個?(?:星期|禮拜|小時|月|早上|晚上)|(?:星期|禮拜|[週周])[一二三四五六日天]|(?:早上|上午|中午|下午|傍晚|晚上)(?![好茶])|{CLOCK}|'          # 「快下班了」 says why, not when
         r'(?:\d{1,3}|[一二兩三四五六七八九十半]{1,3})\s*個?\s*(?:分鐘?|小時|鐘頭)(?:之|以)?後|(?<!快)(?<!快要)(?<!趕著)(?<!準備)[上下]班|'
         r'\btomorrow\b|\btonight\b|\bevery (?:day|morning|evening|hour|week)\b|\bat \d{1,2}\b|\bin \d+ (?:min|hour)\w*')
ONLY_IF = (r'(?:如果|假如|要是|萬一)(?!可以|方便|有空|能|行)|(?<!可以)(?<!方便)(?<!有空)(?<!行)的話|(?:空|用完|沒|光|拿走)了?就|(?:只要|一旦)[^，。]{1,12}就(?!好|行|可以|是|對)|'
           rf'(?:按|喊|叫|(?<![過回拿下起出進上接])來|走|滿|響|亮|(?:門|燈|機器|電源?)開|出現|看到|需要|缺|少|不夠|有人|(?<![{CARRY}開])到)[^，。]{{0,3}}就(?!好|行|可以|是|對)|'          # 「有人按鈴就送」
           r'(?<!等)等(?!一下|等|會|待|下)(?!.{0,8}[送做拿載弄]完).{1,12}?再|\b(?:if|when|once) (?:the|it|there|he|she|they|some)\w*')

class Wish(NamedTuple):
    needed: list          # [(thing, place id)] every clause that says both
    allowed: set          # the same and what else it may mean
    loose: list           # [[pairs]] of each of these at least one: two things and two places in one breath
    unknown: set          # things the arm has no setting for
    nowhere: set          # places that are on no list
    count: dict           # {(thing, place id): how many}, only when more than one is wanted; place id None: it was not said
    urgent: bool
    avoided: set          # places ruled out
    drives: list          # places where only the vehicle shall go
    unsure: set           # things that are wanted, but the words do not say clearly where
    nothing_for: set      # places where something is to be brought that was not named, or that the arm cannot handle
    undecided: bool       # 「我再想一下」: not an order yet
    unclear: str          # the words that leave open how many, or that want too many: 「幾個」
    taken_from: set       # places where the thing stands that is wanted: there is no arm
    either: bool          # 「杯子或瓶子」: one of them, not both
    steps: list           # needed and drives in one line, as they are to be done: [(thing or None, place id)]
    maybe: set = frozenset()          # places that were named without a word about what to do there: 「門口」. The model may send the vehicle there

    def missing(self, ordered):
        """What was asked for and is not among the ordered (thing, place) yet"""
        out = [p for p in self.needed if p not in ordered]
        return out + [group[0] for group in self.loose if not any(p in ordered for p in group)]


def _goals(text, places):
    """Places a clause names as a goal, without 「從貨架」 and 「貨架上的瓶子」"""
    found = list(dict.fromkeys(pid for start, end, pid in _named(text, places) if not re.search(FROM, text[:start], re.I)
                               and not re.match(HAS_ONE, text[end:], re.I) and (not re.match(rf'{THAT_ONE}\s*{WHAT_KIND}{THING}', text[end:], re.I) or re.search(TO_IT, text[:start]))
                               and (not re.match(OF_IT, text[end:]) or re.fullmatch(r'的\W*[吧啦喔啊呀]?\W*', text[end:]) and re.search(IS_FOR, text[:start]))))
    arm = [p for p in places if p.id == ARM]
    return [g for g in found if g != ARM] or [g for g in found if re.search(TO_THE_ARM.replace('ARM', names_of(arm)), text, re.I)]          # 「手臂桌上那個瓶子載去門口」, 「請手臂把杯子放到車上」


def _stands_at(text, places):
    """Places where a thing is to be picked up: the shelf in 「把貨架上的杯子拿到門口」 and 「從貨架拿杯子到門口」"""
    return {pid for start, end, pid in _named(text, places) if pid != ARM and (
        re.match(rf'{FROM_THERE}{THING}', text[end:], re.I) and not re.search(TO_IT, text[:start]) or re.search(r'從\s*$', text[:start]) and not re.match(r'.{0,2}(?:出發|開|出來)', text[end:])
        or re.match(HAS_ONE, text[end:], re.I) or re.search(rf'{THING}.*\bfrom (?:the )?$', text[:start], re.I))}


def asks(clause):
    """Somebody wants to know something, and nothing is to be done for it"""
    return bool(re.search(f'{ASKS}|{TO_KNOW}|{mentions.WHY}', clause, re.I) or re.search(mentions.IS_IT_SO, clause) and not re.search(mentions.KINDLY, clause, re.I))


def remarks(clause, things, goals, there, word, places):
    """Does this part only say how things are? 「貨架上有兩個杯子」, 「送到門口的杯子破了」, 「車子停在充電站」, 「門口的客人說杯子很好看」"""
    if not things:
        return bool(goals and re.search(f'{TELLS}|{STANDS}', clause) and not re.search(r'然後|再|接著|最後', word) and not re.search(r'^\s*[停等待留站在]|請|麻煩|幫|讓|叫|要|先|就[好行]|可以|吧', clause))
    if (goals or there or _named(clause, places) or re.search(r'(?:都|還|全)在|在.{0,8}[上下裡旁邊]', clause)) and re.search(TELLS, clause):
        return True
    if not goals:
        return bool(re.search(DONE, clause.strip()) and not re.search(RUN_OUT, clause, re.I))
    return not re.search(WISH, clause, re.I) and bool(re.search(rf'{THING}\s*(?:很|太|真|非常|特別|蠻|挺|有點)(?!急|趕)', clause, re.I) or unused(re.sub(rf'[^，。；\s]{{1,4}}的?(?={THING})', '', clause, flags=re.I), places))          # no word that wants anything, and some that nobody here knows


def brings_back(task, places):
    """Is something to be taken off the vehicle? Only a part of the sentence counts that names no other place: not 「拿去貨架放」 or 「先放著」"""
    if re.search(r'手臂[^，。；]{0,3}(?:不用|不必|不要|別|先不)動', task):
        return False                                   # and nobody else can do it
    told = False                                       # 「我幫你收好，順便放回桌上」: the person does it
    for c in re.split('[，。；,.;!！]|但是?|可是|(?<=[?？])', task):
        told = bool(re.search(f'{WAS}|{JUST_SAYS}', c)) or told and bool(re.match(r'\s*(?:順便|並且?|然後|再)', c))
        if not told and wants_it_back(c) and re.search(rf'[放擺].{{0,5}}(?:桌|[左右兩]邊|中間|中央|手臂|回)|{OFF}', c, re.I) and not [g for g in _goals(c, places) if g != ARM] \
                and not re.search(rf'放(?:著|一[放邊下旁])|先放|過去|{AN_OLD_ONE}|{DONE}|{TELLS}', c) and not asks(c):
            return True
    return False


def _ruled_out(clause):
    """「杯子不要送」, 「杯子先放著」. But 「拿到門口放著」 only says how it ends"""
    clause = re.sub(IN_NO_HURRY, '', clause, flags=re.I)
    return re.search(NOT, re.sub('[放留]著', '', clause) if re.search(f'[{CARRY}]', clause) else clause, re.I)


def _stranger(clause):
    """A goal that is on no list: 「二樓」 in 「瓶子拿去二樓」"""
    found = re.search(GOAL, re.sub(r'[啦喔哦呀啊吧耶嘛嗎\s]+$', '', clause)) or re.search(EN_GOAL, clause.strip(), re.I)
    name = found.group(1).strip() if found else ''
    return name if name and not re.match(NOT_A_PLACE, name) and not re.search(THING, name, re.I) else None


def _unknown_things(clause, any_name):
    """椅子 in 「把椅子和瓶子送到貨架」, 報紙 in 「報紙送貨架」, 零件 in 「送一箱零件到貨架」"""
    clause = re.sub(IN_TIME, '', clause)
    found = (re.search(f'(?:把|將)([^，。；{CARRY}放裝開]{{1,16}})[{CARRY}放裝]', clause) or re.search(rf'^([^，。；]{{1,16}}?)[{CARRY}](?!.*{THING})', clause, re.I),          # 「主管要送杯子到門口」
             re.search(f'[{CARRY}](?![到去往給過])([^，。；{CARRY}]{{1,12}}?)(?:到|去|給|往|過)', clause))
    parts = [p for f in found if f for p in re.split(AND, f.group(1))]
    cleaned = [re.sub(rf'^{COUNTED}', '', re.sub(rf'^(?:{FILLER})+', '', p.strip())) for p in parts if not re.search(THING, p, re.I)]
    return {p for p in cleaned if re.sub(rf'{FILLER}|{any_name}|系統|機器人?|還|會|[去到往來回在]', '', p, flags=re.I) and not re.search(ITSELF, p)}


def read(task, places):
    any_name = names_of(places)
    task = re.sub(rf'{THING}(?:\s*[和跟與及、]\s*{THING})*\s*的\s*(?={ABOUT_IT})', '', task, flags=re.I)
    spot = rf'(?:{any_name})(?:[那這][邊裡])?'
    item = rf'[^，。；、\s{CARRY}到去給往先再也要]{{0,4}}{THING}'
    text = re.sub(rf'({spot})\s*、\s*(?={spot})|({THING})\s*、\s*(?={item})|({THING}\s*{AMOUNT})\s*、\s*(?={item}\s*(?:{AMOUNT})?\s*(?:$|[，。；、！]))', r'\1\2\3 和 ', task, flags=re.I)          # a list. 「杯子送門口、瓶子送貨架」 is two clauses
    text = re.sub(r'再(?=想|看看|考慮)', '想想', text)                             # 再 would be taken for 「and then」
    text = re.sub(r'(不[要用必]|不需要|別|沒有?|我們?(?:自己|待會兒?|等一下|等等|晚點|之後|會))\s*再', r'\1', text)                 # also here: 「不用再補」, 「我待會再送」
    text = re.sub(r'(我們?(?:會|等一下|等會兒?|待會兒?|晚點|之後)*)\s*再(?=吩咐|交代|告訴|通知|[跟和][你它]說)', r'\1會', text)          # 「晚點我再跟你說」
    text = re.sub(rf'(自走車|車子?|機器人|(?<![回去到往來])手臂)\s*(再|然後|接著)\s*(?=[去到來開回{CARRY}放])', r'\2\1', text)          # 「車子再去貨架」 is cut before 再, and who goes there is still to be seen
    text = re.sub(WHEN_DONE, '然後', text)
    text = turned_round(text, any_name)                                       # 「送門口之前先送…」
    text = re.sub(rf'({spot})\s*(?:就(?=[{CARRY}回去開讓把車幫]|{THING}|{spot})|(?:之後|以後|後(?!面|方|門(?!口)))\s*[就再]?)', r'\1，', text, flags=re.I)      # 「送到門口就送…」, 「送到門口後回充電站」
    text = re.sub(rf'((?:{any_name})\s*{AMOUNT})\s*(?=(?:{any_name})\s*{AMOUNT})|({any_name})\s*(?={AMOUNT}\s*(?:[到去往給]|[{CARRY}]|{any_name}))',
                  lambda m: f'{m.group(1) or m.group(2)}，', text, flags=re.I)                                 # 「門口兩個貨架一個」, 「兩個到門口一個到貨架」
    go_name = vehicle_tools.GO_NAME.format(names=any_name)
    parts, word = [], ''                                                # [(a clause, what stands between it and the one before: 「，再」)]
    for i, piece in enumerate(re.split(f'({CLAUSE})', text, flags=re.I)):
        if i % 2 or not piece.strip():
            word += piece
        else:
            parts.append((piece, word))
            word = ''
    steps, allowed, loose, count = [], set(), [], {}
    unknown, nowhere, avoided, ruled_out, wanted, strangers, nothing_for, taken_from = set(), set(), set(), set(), set(), set(), set(), set()
    before, waiting, last, alone = [], [], [], []        # the last things; things without a place so far; the last places; places without a thing
    said, newest, came_first, unclear = {}, [], 0, ''                   # {thing: how many of it, in words}; the pairs of the last clause that had some
    spent, first_open = set(), False                                    # things that have a place already; 「先要一個瓶子」, and the place is still to come
    in_all, shared = {}, set()                                          # 「三個瓶子，兩個到門口一個到貨架」: three in all; what was said about parts of them
    maybe, for_people, with_them, lies, by_hand = set(), set(), False, {}, set()          # with_them: the vehicle shall come to where a person is or goes. lies: {thing: the places where it is said to be}. by_hand: places the model must not choose for a thing: a person takes it there, or it is there already
    told = None                                                         # (things, places) of a clause that only tells or asks: 「貨架只剩一個瓶子了，補兩個」
    by_id = {p.id: p for p in places}
    to_the_vehicle = bool(re.search(TO_THE_VEHICLE, text))

    def how_many(pair, words, goals=1, there=0):
        """Write down how many go there, besides those of an earlier clause. Without 「各」 two cups for two places are one for each"""
        nonlocal unclear
        n = there + (_value(words) if words else 1)
        if n > MOST or 1 < goals < n:
            unclear = unclear or words
        elif n > 1 and goals == 1:
            count[pair] = n

    def add(things, goals):
        nonlocal newest
        pairs = [(t, g) for t in things for g in goals]
        for t, g in pairs:
            there = count.get((t, g), 1) if (t, g) in allowed and re.search(ONE_MORE, word + clause, re.I) else 0
            how_many((t, g), each or own.get(t) or number_alone or said.get(t) or like, 1 if each else len(goals), there)
            if t in in_all and (each or number_alone):
                shared.add((t, g))
        allowed.update(pairs)
        spent.update(things)
        taken_from.update(p for t in things for p in lies.get(t, ()) if p not in goals)
        newest = pairs
        if len(things) > 1 and len(goals) > 1:
            loose.extend([[(t, g) for g in goals] for t in things] + [[(t, g) for t in things] for g in goals])
            return
        in_line(pairs)

    def in_line(pairs):
        nonlocal came_first
        pairs = [p for p in pairs if p not in steps]
        if first:
            steps[came_first:came_first] = pairs
            came_first += len(pairs)
        else:
            steps.extend(pairs)

    def tells(clause):
        """A clause that wants nothing done. But 「貨架只剩一個瓶子了，補兩個」, 「杯子掉了，再送一個」, 「客人剛剛到門口，送杯子過去」: what it names may be meant later"""
        nonlocal before, told, newest, alone
        if things or before and there:
            before = things or before
            told, newest = (before, there), []
        if things and re.search(TELLS, clause):
            lies.update({t: set(there) for t in things})
        if not things and there and re.search(PEOPLE, clause):
            alone = [g for g in there if '充電' not in by_id[g].zh[0]]
            for_people.update(there)

    undecided, idle = False, []                                # idle: things with which something is to be done that nobody here can do
    for clause, word in parts:
        things, goals = things_in(clause), _goals(clause, places)
        like = said.get(before[-1]) if before and re.search(SAME, clause, re.I) else None                  # 「兩個杯子送門口，瓶子也一樣」
        first = bool(re.search(THIS_FIRST, clause)) or first_open and not things
        first_open = first and not goals
        picks_up = re.search(PICKS_UP.replace('PLACE', any_name), clause, re.I)          # 「車子去門口拿這張單子」
        if re.search(AN_OLD_ONE, clause, re.I) and not picks_up:
            continue
        if things and not goals and re.search(r'^\s*除了?', clause) and re.search(mentions.OTHERS, task):          # 「除了杯子，其他都送門口」
            continue
        if re.search(UNDECIDED, clause, re.I):
            undecided = True
            ruled_out.update(things or waiting or OBJECTS)            # without a thing it is about the whole sentence
            continue
        there = list(dict.fromkeys(pid for _, _, pid in _named(clause, places) if pid != ARM))
        empty = there if things and re.search(RUN_OUT, clause, re.I) else []          # 「貨架沒有瓶子了」 is a wish
        where = waiting and not things and goals and not re.search(MYSELF, clause)          # 「給我一個杯子，我在門口」 is no remark: it says where to
        if not empty and not where and not _ruled_out(clause) and re.search(f'{WAS}|{JUST_SAYS}', clause):
            by_hand.update(there if re.search(MYSELF, clause) else ())
            tells(clause)
            continue
        vague = re.search(VAGUE, clause)
        if vague and things and not re.search(r'[?？嗎呢]', task):                 # 「送幾個杯子」 is no question
            unclear = unclear or vague.group(1) or vague.group(2)
        elif asks(clause):
            tells(clause)
            continue
        goals = empty or goals
        if not empty and (goals and re.search(DONE, clause.strip()) or any(already(clause, by_id[g]) for g in goals)):
            tells(clause)
            continue
        if _ruled_out(clause) and not empty:
            if goals:
                avoided.update(goals)
                before = waiting = things or waiting           # 「杯子不要送貨架，送門口」
            else:
                ruled_out.update(things)
            continue
        if not empty and not where and remarks(clause, things, goals, there, word, places):
            tells(clause)
            continue
        if things and not goals and (other_work(clause) or re.search(PUT_AWAY, clause)) and not re.search(f'[{CARRY}]', clause):
            before = idle = things                             # 「杯子整理好，車子去門口」, 「車子去門口，杯子收起來」
            continue
        with_them |= bool(not things and not there and re.search(WITH_THEM, clause) and not re.search(f'{TELLS}|{STANDS}', clause))          # 「我在門口，車子過來」
        everything = not things and '車上' not in clause and re.search(EVERYTHING, clause)
        if everything and not goals and re.search(DONE, clause.strip()):                    # 「東西都搬走了，車子回充電站」
            continue
        if everything:
            things = list(OBJECTS)
        elif not things and goals and re.search(rf'{mentions.OTHERS}', clause) and (but := re.search(rf'除了?\s*({THING})', task)):
            things = [t for t in OBJECTS if t not in things_in(but.group(1))]                  # 「除了杯子，其他都送門口」
        if things and not empty and not mentions._kind(clause):
            if goals or re.search(TAKES, clause) or re.search(rf'(?:要|給|幫)[^，。；]{{0,4}}(?:{any_name})', clause):          # 「給我門口的杯子」
                taken_from |= _stands_at(clause, places) - set(goals)
            by_hand.update(_stands_at(clause, places) if not goals else ())          # wherever it goes, not there
            if not re.search(TO_SOMEBODY, clause):
                taken_from.update(pid for pid in there if re.search(FETCHED_THERE.replace('PLACE', names_of([by_id[pid]])), clause, re.I))
        elif not things and not there and re.search(TAKES_IT, clause):
            taken_from.update(p for t in before for p in lies.get(t, ()))          # 「杯子忘在門口了，去拿回來」
        own, each, number_alone = _amounts(clause, things)
        if number_alone and len(things) > 1:                   # 「杯子和瓶子送兩個到門口」: two of which?
            unclear = unclear or (number_alone if _value(number_alone) > 1 else '')
            number_alone = None
        strange = None if goals else _stranger(clause)
        others = _unknown_things(clause, any_name) if (goals or strange) and not everything else set()
        unknown |= others
        wanted.update(things)
        for t in things:
            if t in spent and not re.search('一樣|同樣', clause):              # 「三個杯子送門口，杯子送貨架」: one
                said.pop(t, None)
            if w := each or own.get(t) or number_alone:
                said[t] = w
        if strange and (things or not before):
            nowhere.add(strange)
            strangers.update(things)
            before, waiting = things, []
        elif things and goals:
            later = waiting if re.search(THIS_FIRST, clause) else []          # 「瓶子可以晚點，杯子先送門口」 does not say where the bottle goes
            add([*(t for t in waiting if t not in things and t not in later), *things], goals)
            before, waiting, last, alone = things, [t for t in later if t not in things], goals, []
        elif things:
            if alone or last and re.search(SAME, clause, re.I):
                add(things, alone or last)
                last, alone = alone or last, []
            else:
                waiting = [*waiting, *things]
                in_all.update({t: own[t] for t in things if t in own and _value(own[t]) > 1})
            before = things
        elif goals:
            carries = (re.search(f'[{CARRY}]', clause) or before and (re.search('放(?!著|心|空)', clause) or number_alone or re.search('也(?![有在沒不])|一樣|同樣', clause))) and not re.search(ITSELF, clause) \
                and not (to_the_vehicle and picks_up)
            if (waiting or before and carries) and not others:
                add(waiting or before, goals)
                waiting, last = [], goals
            elif carries:
                alone = [] if others else goals
                nothing_for.update(goals)
            elif re.search('[把將](?!車|它|機器人|自走)', clause):
                nothing_for.update(goals)                      # 「把單子交給老闆，他在門口」
            else:
                alone = [g for g in goals if '充電' not in by_id[g].zh[0]]          # 「去門口，帶一個瓶子」 is for the door, 「先去充電站，瓶子…」 not for the charger
                by_hand.update(g for g in goals if g not in alone)
                if person := re.search(A_PERSON, clause):
                    for_people.update(goals)
                    with_them |= bool(re.search(WITH_THEM, clause.replace(person.group(0), ' ')))          # 「跟我去門口」, 「老闆要去門口請車子跟著去」
                elif re.search(GO, clause, re.I) or re.search(go_name, clause, re.I):
                    in_line([(None, g) for g in goals])
                else:
                    maybe.update(goals)
        elif told and not newest and not waiting and re.search(rf'[{CARRY}要補來加多缺再]', clause) and (each or number_alone or re.search(rf'補|再\s*[{CARRY}]', clause)):
            wanted.update(told[0])                             # 「貨架只剩一個瓶子了，補兩個」, 「杯子掉了，再送一個」: to where?
            said.update({t: each or number_alone for t in told[0] if each or number_alone})
            add(*told)
        elif idle and re.search(f'[{CARRY}]', clause):         # 「杯子洗一洗再送」: to where?
            wanted.update(idle)
        elif each or number_alone:                             # 「瓶子送貨架，要三個」, 「要瓶子，兩個，送貨架」
            words = each or number_alone
            if newest and not waiting:
                if len(newest) > 1 and not each:
                    unclear = unclear or (words if _value(words) > 1 else '')
                for pair in newest:
                    how_many(pair, words)
            elif len(waiting) == 1 or each:
                said.update({t: words for t in waiting})
            else:
                how_many((None, None), words)                  # 「再送兩個」
    for t, words in in_all.items():
        parts_of_it = [p for p in shared if p[0] == t]
        if parts_of_it and sum(count.get(p, 1) for p in parts_of_it) != _value(words):
            unclear = unclear or words
    needed, drives = [p for p in steps if p[0]], [g for t, g in steps if not t]
    if taken_from:
        needed, allowed, loose, wanted, drives = [], set(), [], set(), []
    either = one_is_enough(task, places) and [p for p in dict.fromkeys([*needed, *(p for group in loose for p in group)]) if p[0] not in ruled_out]
    goal_of = {t for t, _ in allowed}
    used = {g for _, g in allowed}
    for t in wanted - goal_of:
        how_many((t, None), said.get(t))
    if loose and count:
        unclear = unclear or next(iter(said.values()), '') or next((OBJECTS[t][2][0] for t, _ in count if t), '幾個')          # 「…，再送杯子到門口」
    needed = [] if either else [p for p in needed if p[0] not in ruled_out]
    drives = [g for g in drives if g not in avoided and g not in used]
    return Wish(needed, {p for p in allowed if p[0] not in ruled_out}, [either] if either else loose,
                unknown, nowhere, count, bool(re.search(URGENT, task, re.I)) and not re.search(IN_NO_HURRY, task, re.I), avoided | by_hand - used - set(drives),
                drives, wanted - goal_of - strangers - ruled_out,
                nothing_for - used, undecided, unclear, taken_from, bool(either), [(t, g) for t, g in steps if ((t, g) in needed if t else g in drives)],
                maybe | (for_people if with_them else set()))


# ---- how many
AMOUNT = rf'{NUMBER}\s*(?:[{MEASURE}]|打)(?!\s*(?:子|人|月|星期|禮拜|小時|鐘頭|地方|地點|位置|站))'
TIMES = r'[xX×*＊]\s*\d{1,3}(?!\d)'
OF_THINGS = (rf'(?P<n1>{AMOUNT}|{NUMBER})(?:[^，。；\s{CARRY}到去]{{1,4}}的)?\s*(?P<t1>{THING})|(?P<t2>{THING})\s*(?P<n2>{TIMES}|{AMOUNT})')
EACH = rf'(?:各|都)\s*(?:[{CARRY}要給來]|需要)*\s*({AMOUNT})'
VAGUE = rf'(?<!了)[{CARRY}要]\s*(好?幾[{MEASURE}])|([那這]幾[{MEASURE}]|(?:一些|一堆|很多|好多)(?=\s*(?:[^，。；\s]{{0,3}}的|[空大小新舊]{{1,2}})?\s*{THING}|\s*[到去過來]|\W*$)|好幾[{MEASURE}]|數[{MEASURE}]|[{U}]{{2}}\s*[{MEASURE}])'


def _amounts(clause, things):
    """({thing: words}, the words for each of them, words that stand alone) of one clause: 「兩個杯子」, 「各兩個」, 「要三個」"""
    def take(pattern):
        nonlocal clause
        m = re.search(pattern, clause, re.I)
        if m:
            clause = clause[:m.start()] + ' ' * len(m.group(0)) + clause[m.end():]
        return m
    clause = re.sub(r'第\s+', '第', clause)
    clause = re.sub(rf'第{NUMBER}\s*[{MEASURE}]?', lambda m: ' ' * len(m.group(0)), clause)                      # 「第二個瓶子」 is one
    if len(things) > 1:
        clause = re.sub(rf'{AMOUNT}\s*(?=都|全|一起)', lambda m: ' ' * len(m.group(0)) if _value(m.group(0)) == len(things) else m.group(0), clause)
    own, each = {}, take(EACH)
    while m := take(OF_THINGS):
        own.setdefault(things_in(m['t1'] or m['t2'])[0], (m['n1'] or m['n2']).strip())
    alone = [m.group(0).strip() for m in re.finditer(rf'{TIMES}|{AMOUNT}', clause, re.I)]
    return own, each and each.group(1).strip(), max(alone, key=_value, default=None)


def _value(words):
    """12 from 「十二個」 and 「一打」"""
    return number(re.search(NUMBER, words, re.I).group(0)) * (12 if '打' in words else 1)


def not_now(task):
    """The word that says so, or None. 「九點以前」 is no such word: now is before"""
    task = re.sub('因為[^，。,;；]*', '', task)          # why, not when
    for m in re.finditer(f'{LATER}|{ONLY_IF}', task, re.I):
        by_us = '到' in m.group(0) and m.group(0)[-1] == '就' and re.search(f'[{CARRY}放][^，。,;；]*$', task[:m.start() + 1])          # 「瓶子送到貨架就回充電站」
        if not re.match(r'\s*半?\s*[之以]?前', task[m.end():]) and not by_us:
            return m.group(0)
    return None


# ---------- corrected, or not decided ----------
OOPS = r'(?:啊|喔|噢|欸|哎呀?|唉呀?|呃|[\s，,])*'
TAKE_BACK = (rf'(?:[\s，,。；;、.!！]+{OOPS}(?:(?:不對)+|不是|[說講打寫]?錯了?|更正|口誤)(?:啦|喔|了|啊|欸)*(?:[\s，,。；;、:：.!！]+|$)|(?<=[^，,。；\s])不對(?=是|應該))'
             rf'(?:{OOPS}(?:應該|其實|我是說|我說|我要|要|改成?))*\s*是?\s*')


def settled(task, places):
    """「杯子送門口，不對，是貨架」 → 「杯子送貨架」. None when something is taken back and nobody can say what is left"""
    def spans(text):
        """Where it names a place, a thing, an order, an amount"""
        return [[(start, end) for start, end, _ in _named(text, places)], *([m.span() for m in found] for found in (
            re.finditer(THING, text, re.I), mentions.sequences(text), re.finditer(AMOUNT, text, re.I)))]
    m = re.search(TAKE_BACK, task)
    before, after = (task[:m.start()], task[m.end():]) if m else ('', '')
    if not any(spans(before)):
        return task
    cut = max(before.rfind(c) for c in '，,。；;') + 1
    old, new = before[cut:], re.split(r'[，,。；;!！]', after)[0]
    swaps = []
    for was, now in zip(spans(old), spans(new)):
        if now and len(was) != 1:
            return None
        if now:
            swaps.append((*was[0], new[now[0][0]:now[-1][1]].strip()))
    for start, end, words in sorted(swaps, reverse=True):
        old = old[:start] + words + old[end:]
    return before[:cut] + old + after[len(new):] if swaps else None


def open_choice(task, places):
    """「門口還是貨架」, or None. 「杯子還是送到門口」 is no choice, and 「第 3 張是送門口還是貨架」 is a question about an order"""
    if not re.search(mentions.AN_ORDER, task, re.I):
        for m in re.finditer('還是', task):
            for spans in ([(start, end) for start, end, _ in _named(task, places)], [x.span() for x in re.finditer(THING, task, re.I)]):
                left = [start for start, end in spans if end <= m.start() and not task[end:m.start()].strip(' ，,')]
                right = [end for start, end in spans if start >= m.end() and re.fullmatch(rf'(?:[是要去到{CARRY}]|\s)*', task[m.end():start])]
                if left and right:
                    return task[left[-1]:right[0]]
    return None


OTHER_WORK = (rf'(?:整理|收拾|清理|打掃|修理|維修|休息(?![站區室間])|[裝倒加]滿?[水茶油]|[裝倒加]滿|倒掉|加熱|洗[一了]?洗|洗乾淨|清洗|洗(?:一下)?{THING}|擦[一了]?擦|擦乾淨|丟掉|打開(?!網頁)|蓋上|關(?:門|燈|上)|開燈|'
              rf'(?:通知|告訴|提醒)(?:我們?|他|她|大家)|叫(?:我們?|他|她)(?![{CARRY}去到])|跟(?:我們?|他|她)(?:說|講))(?!好?的|過的)')


def other_work(task):
    """Words for work that neither arm nor vehicle can do, or None: 「裝滿水」"""
    m = re.search(OTHER_WORK, task)
    only_asks = m and re.match('告訴|通知|提醒|跟', m.group(0)) and re.search(r'[嗎?？]|哪|什麼|多少|幾|誰', task)          # 「還有哪些，可以告訴我嗎」
    return None if only_asks or m and m.group(0) == '休息' and '充電' in task else m and m.group(0)


EVERYDAY = (r'準備|休息|[照按依]順序|依序|各\s*[一1]|\b(?:first|next|front|top)\b|不好意思|拜託|麻煩|請問?|[多感]謝|謝啦|哈囉|你好|[早午晚]安|好嗎|可以|方便|有空|等等|有人|人家|老闆|客人|先生|小姐|同事|主管|經理|朋友|大家|自己|[這那]裡|[這那]邊|[這那]裏|現在|今天|目前|順便|另外|還有|'
            r'等我(?:通知|電話|說)|那麼|這樣|樣子|什麼|沒有|沒關係|沒事|就好|就行|好了|越快越好|盡量|直接|繼續|一直|一下|一點|一起放?|一樣|也是|都是|桌上|上面|上車|車上|放到|拿去|拿來|過去|過來|回來|回去|需要|想要|要求|幫忙?|記得|知道|'
            r'急著|正在|已經|應該|其實|但是|可是|不過|因為|所以|如果|的話|時候|之後|以後|之前|以前|然後|接著|最後|首先|接下來|完成|結束|補貨?|缺貨?|用完|沒了|不夠|東西|物品|[自小]走車|車子?|叫車?|讓|跑|和|跟|與|及|比較|最前|最快|[說講打寫按]錯了?|處理|分別|特別|變成|地方|旁邊|附近|倒數|開去|開到|開回|前往|停在|待在|喝水|口渴|'
            r'\b(?:please|can|could|would|will|you|your|bring|take|carry|deliver|put|send|get|give|drive|come|move|need|want|have|the|and|then|from|with|for|into|onto|over|there|here|this|that|these|those|it|its|them|'
            r'me|my|us|our|now|both|too|also|just|one|some|more|back|order|orders|number|thanks|thank|hello|area|table|vehicle|robot|car)\b')


def unused(task, places):
    """Words that neither the rules nor everyday language explain. Whatever they say, the person reads that it was not done"""
    names = names_of(places)
    for m in reversed(mentions.sequences(task)):
        task = task[:m.start()] + ' ' * len(m.group(0)) + task[m.end():]
    known = '|'.join((names, IN_TIME, mentions.ALONE, rf'{NUMBER}\s*(?={THING})', THING, EVERYDAY, TIMES, AMOUNT, mentions.SEVERAL, mentions.NTH, URGENT, mentions.CANCEL, mentions.LAST, mentions.NEXT, mentions.RUNNING, mentions.OTHERS, mentions.ALL,
                      mentions.THOSE, mentions.CHANGE, mentions.AGAIN, mentions.FAILED, mentions.KNOWN, OTHER_WORK, IN_NO_HURRY, EVERYTHING, FILLER, f'[{CARRY}]'))
    return re.findall(r'[\u4e00-\u9fff]{2,}|[a-z]{3,}|\d+', re.sub(known, ' ', task, flags=re.I), re.I)


# ---------- stop ----------
NOT_TO_MOVE = r'危險|(?:^|車子?|手臂|機器人?|你們?|先)不[用必准許]動'
WHAT_NEXT = r'\s*(?:會|要|換|輪到?|再|就)*(?:先|接著)?(?:做|送|處理|跑|去|是)?\s*(?:哪|[什甚]麼|誰|幾)'
WEAK = rf'(?:等一下|等等)(?!{WHAT_NEXT})|小心|\bwait\b|別開|不要開|先別|慢點'          # 「等一下會先做哪一張」 asks


HAS_STOPPED = rf'停(?:過|了\s*(?:一下|很久|好久|多久|半天|幾|{NUMBER}))|[個得]不停|不停地'          # 「車子剛剛在門口停了一下」 tells something, 「停一下」 is an order


def brake(task, places):
    """Is this a stop? The machines work while people give orders, so 「等一下再把瓶子送去門口」 must not stop them, but 「停！瓶子要掉了」 must"""
    task = re.sub(HAS_STOPPED, '', task)
    if any(re.search(STOP, c, re.I) and not re.search(rf'{ASKS}|(?:為什麼|為何|怎麼)(?!.*不停)', c, re.I) for c in re.split(r'[，。,.;；、！!？?\n]', task)) or re.search(NOT_TO_MOVE, task):
        return True
    return bool(re.search(WEAK, task, re.I)) and not things_in(task) and not _named(task, places) and not mentions.numbers(task)[0]          # 「第 2 張等等再做」


def explain(task, places):
    """How the program reads a sentence, for people: one line for everything it finds"""
    task = tidy(task, places)
    left = settled(task, places)
    if left is None or (choice := open_choice(task, places)):
        return ['前後不一樣，會先問，不會下單' if left is None else f'要你選一個（{choice}），會先問，不會下單']
    place, zh, w = {p.id: p.zh[0] for p in places}, {t: names[0] for t, (_, _, names) in OBJECTS.items()}, read(left, places)
    out = [f'改口了，讀成：{left}'] if left != task else []
    task = left
    later, other = not_now(task), mentions.change(task, places)
    out += ['這是喊停'] if brake(task, places) else []
    if later and (w.needed or w.drives):
        out.append(f'要等時間或條件（{later}），不會下單')
    if w.unclear:
        out.append(f'數量不清楚（{w.unclear}），會先問，不會下單')
    out += [f'要下單：{zh[t]} → {place[p]}' + (f'，{w.count[t, p]} 個' if (t, p) in w.count else '') for t, p in w.needed]
    out += [f'要下單：車子 → {place[p]}' for p in w.drives]
    out += [('其中一張就好：' if w.either else '至少要有一張：') + '、'.join(f'{zh[t]} → {place[p]}' for t, p in group) for group in w.loose]
    if w.taken_from:
        out.append('東西在' + '、'.join(place[p] for p in w.taken_from) + '，那裡沒有手臂，不會下單')
    if w.unknown:
        out.append('手臂不會拿：' + '、'.join(sorted(w.unknown)))
    if w.nowhere:
        out.append('清單上沒有的地點：' + '、'.join(sorted(w.nowhere)))
    if w.urgent:
        out.append('急件')
    if w.undecided:
        out.append('還沒決定')
    if extra := other_work(task):
        out.append(f'不會做：{extra}')
    old = mentions.parts(task, (), places)
    if other and mentions.replaces(other, [kind for kind, _ in old], w.needed):
        old = []
    out += [{'cancel': '取消單子', 'first': '改順序'}[kind] + f'：{words}' for kind, words in old]
    if other and not old:
        out.append(f'改一張單：{other[0].strip("，, ")}，{other[1]}')
    elif not w.needed and re.search(mentions.AGAIN, task, re.I):
        out.append('再做一次以前的單')
    if mentions.asks(task):
        out.append('問單子的進度')
    return out or ['和下單無關，交給模型回答']


if __name__ == '__main__':
    sys.path.append(str(REPO / 'projects/any_site/scripts'))
    from site_data import Site
    for sentence in sys.argv[1:] or ['杯子送門口，瓶子也一樣']:
        print(sentence, *explain(sentence, tuple(Site('cell').places)), sep='\n    ')
