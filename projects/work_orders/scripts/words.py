"""The words wishes.py and mentions.py both need: numbers, and the names of the things the arm can handle"""
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / 'projects/arm_vehicle/scripts'), str(REPO / 'ai-agent')]
from robot_agent.arm_tools import EN_OBJECTS, OBJECTS  # noqa: E402

# ---- some keyboards and speech programs write simplified characters. Only those that occur in orders and mean nothing else there
SIMPLIFIED = str.maketrans('张单号个两几没还这边么为后里来过给对错应该实现从带运递载马赶紧尽点种样东们说话吗时间钟请谢烦帮数订问谁处头机动变换复删销减优级队调顺总够满补线会议楼办厅厂库区门车货装电继续别开关刚进务员仓体备状态项确认让记试误'
                           '码双条层轮轻较输达远连选响灯听写况净压却当归愿户报扫挡废异圆块图场坏检标测笔纸红蓝绿组结经网联药规视觉计设诉语词贵费险随难题领预顶风饮齐无旧断据暂刹闭热钮键显页资讯发迟柜栋厨护师医学书园壶饭盘篮锅铁钢钉胶绳产质导',
                           '張單號個兩幾沒還這邊麼為後裡來過給對錯應該實現從帶運遞載馬趕緊盡點種樣東們說話嗎時間鐘請謝煩幫數訂問誰處頭機動變換復刪銷減優級隊調順總夠滿補線會議樓辦廳廠庫區門車貨裝電繼續別開關剛進務員倉體備狀態項確認讓記試誤'
                           '碼雙條層輪輕較輸達遠連選響燈聽寫況淨壓卻當歸願戶報掃擋廢異圓塊圖場壞檢標測筆紙紅藍綠組結經網聯藥規視覺計設訴語詞貴費險隨難題領預頂風飲齊無舊斷據暫煞閉熱鈕鍵顯頁資訊發遲櫃棟廚護師醫學書園壺飯盤籃鍋鐵鋼釘膠繩產質導')


def traditional(text):
    return re.sub('茶幾', '茶几', text.translate(SIMPLIFIED))


# ---- numbers
UNIT = {'一': 1, '二': 2, '兩': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9}
ENGLISH = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10}
U = ''.join(UNIT)
WHOLE = rf'(?![\d十{U}])'                       # the number ends here: 「二」 in 「十二」 is no number of its own
NUMBER = rf'(?:(?<![\d十{U}])(?:\d{{1,3}}|[{U}]?十[{U}]?|[{U}]){WHOLE}|\b(?:{"|".join(ENGLISH)})\b)'


def number(word):
    """12 from 「12」 and 「十二」, 2 from 「兩」 and 'two'"""
    word = word.strip().lower()
    if word.isdigit():
        return int(word)
    if word in ENGLISH:
        return ENGLISH[word]
    tens, ten, ones = word.partition('十')
    return UNIT.get(tens, 1) * 10 + UNIT.get(ones, 0) if ten else UNIT[word]


# ---- things
NAMES = sorted(((n, t) for t, (_, _, zh) in OBJECTS.items() for n in (*zh, *EN_OBJECTS[t])), key=lambda p: -len(p[0]))
THING = '(?:' + '|'.join(rf'(?<![a-zA-Z]){n}s?(?![a-zA-Z])' if n.isascii() else re.escape(n) for n, _ in NAMES) + ')(?![墊蓋架套刷塞])'          # no \b: 「cup和瓶子」 is one word to it. 「杯墊」 is no cup
CARRY = '送拿載帶搬運遞'
MEASURE = '個支只瓶杯罐件份趟次組'                # how things are counted; orders are counted with 張


def things_in(text):
    """['cup', 'bottle'] in the order in which they are named"""
    out = []
    for m in re.finditer(THING, text, re.I):
        thing = next(t for n, t in NAMES if re.fullmatch(n + ('s?' if n.isascii() else ''), m.group(0), re.I))
        if thing not in out:
            out.append(thing)
    return out


# ---- what a sentence wants, in one word
SOON = rf'(?:{NUMBER}|幾)\s*分鐘?\s*[之以]?內|半\s*個?\s*(?:小時|鐘頭)\s*[之以]?內|\bwithin\b.{{1,12}}\bminutes?\b'          # 「三分鐘內要到」
URGENT = SOON + r'|(?<!不)(?<!不太)(?<!別)(?<!不用)急(?!診|救)|(?:比較|很)趕|(?<!不)趕時間|馬上|立刻|立即|趕快|趕緊|盡快|儘快|(?<!不用)(?<!別)(?<!不要)快一?[點些]|(?:要|(?<!趕)(?<!盡)(?<!儘))快(?=[送拿載帶搬]|\s*$)|火速|優先|插隊|\b(?:urgent|immediately|asap|right away|hurry|quickly)\b'
STRUCK_OUT = (r'(?<!不要)(?<!不用)(?<!不必)(?<!不能)(?<!別)(?<!被)(?:取消|刪|撤|作廢)(?!錯|[掉過了]*的(?!\s*就?是))|'          # only said about orders. 「取消的那張」 says which one
              r'(?<!not )(?<!don.t )\b(?:cancel|delete|remove|drop)\b')
TOLD_NOT = rf'(?:(?<!要)不要|不用|不必|(?<!需)不需要|(?<![分特各個])別)(?=了|啦|囉|喔|[{CARRY}做弄去到放留]|[那這](?!麼|樣)|第|的|\s*[#\d]|{THING}|\s*$)'          # not 「不要急」「不用謝」


# ---- places
def names_of(places):
    """Every name of every place as one pattern, the longest first"""
    return '|'.join(sorted((re.escape(n) for p in places for n in (*p.zh, *p.en)), key=len, reverse=True)) or '$^'


def turned_round(text, names):
    """「瓶子放到門口之前，先送杯子到貨架」 → 「瓶子放到門口，先送杯子到貨架」: 先 alone says that the cup comes first"""
    return re.sub(rf'((?:{names})(?:[那這][邊裡])?|{THING})\s*(?:之前|以前|前)[\s，,]*(?=先)', r'\1，', text, flags=re.I)


# ---- before any rule reads a sentence
HAN, ENDS = '[\u4e00-\u9fff]', '[，。,.;；！!？?\n]'


def tidy(text, places=()):
    """Traditional characters; a space where an English word touches a Chinese one, 「送cup到door」, or nobody sees where the word ends; a comma for
    a space between two clauses, 「杯子送門口 瓶子送貨架」. A name of the site that has both, 「VIP室」, stays as it is"""
    both = '|'.join(re.escape(n) for p in places for n in (*p.zh, *p.en) if re.search('[a-z]{3}', n, re.I) and re.search(HAN, n)) or '$^'
    edge = f'(?<=[a-z]{{3}})(?={HAN})|(?<={HAN})(?=[a-z]{{3}})'
    text = ''.join(part if i % 2 else re.sub(edge, ' ', part, flags=re.I) for i, part in enumerate(re.split(f'({both})', traditional(text), flags=re.I)))
    return _commas(_counted(text, names_of(places)), names_of(places)) if re.search(HAN, text) else text


def _counted(text, place):
    """「杯子2瓶子3送門口」 → 「杯子2個瓶子3個送門口」, the way a list is typed. Cup 1 and cup 2 in the same sentence may be their names"""
    bare = rf'({THING})\s*(\d{{1,2}})(?!\s*[瓶杯](?!子))(?=\s*(?:$|[，,。；;、！!？?\n]|{THING}|{place}|[{CARRY}去給放要]|到(?!\s*\d)))'
    found = [(things_in(m.group(1))[0], m.group(2)) for m in re.finditer(bare, text, re.I)]
    if len(dict(found)) < len(set(found)) or re.search(f'第|{STRUCK_OUT}|{TOLD_NOT}', text, re.I):
        return text
    return re.sub(bare, r'\1\2個', text, flags=re.I)


AN_ORDER = rf'第\s*{NUMBER}(?!\s*[個次天樓])|{NUMBER}\s*號|(?:單號|訂單)\s*{NUMBER}|#\s*\d|[那這上下一]張|的\s*(?:訂?單|都)|全部|所有|通通|統統'
DO_WITH_IT = rf'{STRUCK_OUT}|{TOLD_NOT}|[先再重]\s*[做處弄辦來{CARRY}]|優先|最前|前面|改|換|[很較]急'


def _commas(text, place):
    """A space is a comma when whole clauses stand before and after it. 「把 杯子 送到 門口」 only has spaces between words"""
    new, in_the_book = rf'(?=.*(?:{THING}|車))(?=.*(?:{place}|充電))', rf'(?=.*(?:{AN_ORDER}))(?=.*(?:{DO_WITH_IT}))'
    after = rf'{new}|{in_the_book}|(?:就|再|然後|最後|先|\s)*[回去到開].*(?:{place}|充電)|.*(?:{THING}|{place})(?:[那這][邊裡])?\s*(?:也|一樣|同樣)'
    out = ''
    while space := re.search(r'(?<=\S) +(?=\S)', text):
        out, text = out + text[:space.start()], text[space.end():]
        clause, right = re.split(f'{ENDS}|然後|接著', out)[-1], re.split(ENDS, text)[0]
        left = re.split('再|先', clause)[-1]
        done = re.match(in_the_book, clause, re.I) or re.match(new, left, re.I) or re.search(place, left, re.I) and re.search(THING, out, re.I)          # 「杯子要兩個，送包裝區 門口也一樣」
        amount = re.search(rf'{NUMBER}\s*[{MEASURE}]?$', left) and (not re.search(THING, left, re.I) or re.search(f'{NUMBER}$', left)) and not re.search(rf'(?:{AN_ORDER})$', left)          # 「門口要兩個 cup」
        goes_on = amount or re.match('[張號]', right) or re.search(f'{THING}$', left, re.I) and re.match(rf'{NUMBER}\s*[{MEASURE}](?!\s*{THING})', right, re.I) or re.search(rf'(?:(?<![先再重不])[{CARRY}要]|[到去給往在把將跟和與及從是的改第缺需少補])\s*(?:{NUMBER}\s*[{MEASURE}])?$', clause) or (
            re.search('不[用要必]$', clause) and re.match(f'[{CARRY}做弄去了]', right))
        begins = re.match(after, right, re.I) or re.match(rf'[^\s{CARRY}到去給往先再也要]{{0,4}}{THING}', right, re.I) and re.search(place, text, re.I)
        out += '，' if done and not goes_on and begins and not re.match('還是|或|[跟和與及]', right) else space.group(0)
    return out + text
