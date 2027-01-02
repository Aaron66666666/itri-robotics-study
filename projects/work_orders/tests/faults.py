#!/usr/bin/env python3
"""Would the tests notice a mistake? Breaks the program on purpose, one thing at a time, in copies in a temporary folder.

  faults.py [WORKERS [WORD ...]]        (source scripts/env.sh first; 10 workers need about 1.5 minutes for all of them)

WORD: only the faults with this word in their name. NOT APPLIED: the right text is not in the program any more, and the fault has to be
written again.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
REPO = HERE.parents[1]
FAULTS = [          # what is wrong, file, the right text, the wrong text, the tests that have to fail
    ('停 does not halt the machines', 'foreman.py', "            self.cell.halt()                 # first of all", "            pass                 # first of all", 'foreman'),
    ('go on although the hand is full', 'foreman.py', "            if self.cell.hand_full:\n                raise Trouble('手臂上次", "            if False:\n                raise Trouble('手臂上次", 'foreman'),
    ('go on although it is lost', 'foreman.py', "            lost = self._lost()\n            if lost:\n                raise Trouble(lost)\n            self._last", "            lost = self._lost()\n            self._last", 'foreman'),
    ('a second one after the break', 'foreman.py', "if o.loaded and self._stands_at(o.place):           #", "if False:  #", 'foreman'),
    ('waits for ever although others wait', 'foreman.py', "            if others and time.monotonic() > self.until:", "            if False:", 'foreman'),
    ('gives up although nobody else waits', 'foreman.py', "            if others and time.monotonic() > self.until:", "            if time.monotonic() > self.until:", 'foreman'),
    ('failures without end', 'foreman.py', "        if self.failures >= TOO_MANY:", "        if False:", 'foreman'),
    ('leaves the thing on the tray', 'foreman.py', "                why += '，{}已經放回{}'.format(*self._bring_back())", "                pass", 'foreman'),
    ('button at the charger without a look', 'foreman.py', "            if self._lost():\n                raise Trouble('雷射看到的還是", "            if False:\n                raise Trouble('雷射看到的還是", 'foreman'),
    ('no check of the machines before an order', 'foreman.py', "        if problem:                          # found", "        if False:                          # found", 'foreman'),
    ('goes on without the watcher', 'foreman.py', "        o = None if self.broken or", "        o = None if", 'foreman'),
    ('done without anybody taking it', 'foreman.py', "        while gone < 3:", "        while False:", 'foreman'),
    ('a mistake in the program is not noticed', 'foreman.py', "            self.cell.halt()\n            traceback.print_exc()\n            self._ask(o,", "            traceback.print_exc()\n            self.book.fail(o.id,", 'foreman'),
    ('works while paused', 'book.py', "return None if self.paused or self.running else", "return None if self.running else", 'book'),
    ('urgent ones are not first', 'book.py', "key=lambda o: (-o.front, not o.urgent, o.id)", "key=lambda o: (-o.front, o.id)", 'book'),
    ('does a half order again by itself', 'book.py', "self.ask(o.id, '程式中斷過，不知道做到哪裡')", "self.fail(o.id, 'x')", 'book'),
    ('the same order twice', 'book.py', "for o in self.orders.values() if ref else ():", "for o in ():", 'book'),
    ('half a line stays', 'book.py', "            os.ftruncate(self._fd, len(whole))\n", "            pass\n", 'book'),
    ('formulas in the table', 'book.py', "return \"'\" + text if text[:1] in", "return text if text[:1] in", 'book'),
    ('other web sites may give orders', 'server.py', "if self.headers.get('Origin') not in (None, *", "if False and self.headers.get('Origin') not in (None, *", 'server'),
    ('any name of a host', 'server.py', "if self.headers.get('Host', '') not in s.ours:", "if False:", 'server'),
    ('any kind of content', 'server.py', "!= 'application/json':", "== 'never':", 'server'),
    ('the whole network can reach it', 'server.py', "ThreadingHTTPServer(('127.0.0.1', port), handler)", "ThreadingHTTPServer(('0.0.0.0', port), handler)", 'server'),
    ('the watcher does not stop the machines', 'watch.py', "            self.stop_machines()\n", "            pass\n", 'watch'),
    ('he waits for the terminal', 'screen.py', "        self.lines.put(text)\n", "        print(text, file=self.out, flush=True)\n", 'screen'),
    ('a closed window ends the printing', 'screen.py', "except (OSError, ValueError):", "except ValueError:", 'screen'),
    ('a second request to leave interrupts the first', 'screen.py', "            signal.signal(s, signal.SIG_IGN)\n        raise", "            pass\n        raise", 'screen'),
    ('Ctrl+Z freezes everything', 'watch.py', "    no_ctrl_z()\n", "", 'screen'),
    ('the watcher never ends while the terminal is held up', 'watch.py', "    if not screen.last():", "    if screen.last() is None:", 'screen'),
    ('who kills the foreman by name kills the watcher too', 'work.sh', '"$WORK/scripts/watch.py" "$@"', '"$WORK/scripts/watch.py" "$WORK/scripts/work.py" "$@"', 'watch'),
    ('a second foreman stops the first one', 'watch.py', "brakes=code != CANNOT_START", "brakes=True", 'watch'),
    ('a simulation that was opened again is a crash', 'watch.py', "        if code == NEW_SCENE:", "        if False:", 'watch'),
    ('does not notice that the simulation was opened again', 'where.py', "min_backward=Duration(seconds=-1)", "min_backward=None", 'where'),
    ('thinks of a new simulation at every hiccup of the clock', 'where.py', "min_backward=Duration(seconds=-1)", "min_backward=Duration(seconds=-0.01)", 'where'),
    ('what the foreman left goes on', 'watch.py', "        for pid, group in children(os.getpid()):", "        for pid, group in []:", 'watch'),
    ('hanging is not noticed', 'watch.py', "if code is None and time.monotonic() - self.heard <", "if code is None or time.monotonic() - self.heard <", 'watch'),
    ('starts again without end', 'watch.py', "elif len(self.starts) >= self.most:", "elif False:", 'watch'),
    ('the clock gives an order again after a restart', 'triggers.py', "via='schedule', ref=ref)", "via='schedule')", 'triggers'),
    ('the clock makes up for everything', 'triggers.py', "if due <= now < due + LATE and", "if due <= now and", 'triggers'),
    ('refills as often as it is told', 'triggers.py', "            if o.state in OPEN:\n                return o\n", "            pass\n", 'triggers'),
    ('tries again at once', 'triggers.py', "if last and last.state == FAILED and", "if False and", 'triggers'),
    ('the model may order anything', 'desk.py', "        if (thing, pid) in w.allowed or (thing in w.unsure", "        if True or (thing in w.unsure", 'desk'),
    ('the model is not sent back', 'desk.py', "while not reply.tool_calls and (missing", "while False and (missing", 'desk'),
    ('sent back three times and no more', 'desk.py', "            if len(missing) < self.least:\n                self.left, self.least = AGAIN, len(missing)\n", "", 'desk'),
    ('sent back without end', 'desk.py', "            if not self.left:\n                break\n", "", 'desk'),
    ('several are only cancelled, not sent elsewhere', 'desk.py', " or not things_in(correction[1])):", "):", 'desk'),
    ('first, and a second one of it', 'desk.py', "        if first & set(w.needed) and not", "        if False and not", 'no_request'),
    ('cancels whatever the model says', 'desk.py', "        if str(number) in map(str, fits):\n", "        if True:\n", 'desk'),
    ('does at once what is for later', 'desk.py', "(word := wishes.not_now(text))", "(word := None)", 'desk'),
    ('停 waits for the model', 'desk.py', "        if button == 'stop':\n            self.foreman.stop(by)", "        if button == 'never':\n            self.foreman.stop(by)", 'desk'),
    ('believes to stand anywhere', 'where.py', "BAD, GOOD = 0.12, 0.40", "BAD, GOOD = 0.95, 0.01", 'where'),
    ('judges while it moves', 'where.py', "if self.silent() or not self.stands():\n            return None", "if self.silent():\n            return None", 'where'),
    ('drives blind', 'where.py', "if self.cell.vehicle.moving_to and self.silent():", "if False:", 'where'),
    ('empty vehicle is sent', 'wishes.py', "                nothing_for.update(goals)\n", "                drives += goals\n", 'wishes'),
    ('everything but 2 cancels 2', 'mentions.py', "kept = which(spared, orders, places, by=by).orders if spared else list(others)", "kept = []", 'mentions'),
    ('cancels on words nobody understood', 'mentions.py', "            found = Meant(found.orders, False)                   # it speaks", "            pass                   # it speaks", 'mentions'),
    ('just now means anybody', 'mentions.py', "mine = [o for o in found if by and o.by == by]", "mine = []", 'mentions'),
    ('cancels one of several', 'mentions.py', "    return Meant(found, bool(every or len(found) < 2 or", "    return Meant(found, bool(True or", 'mentions'),
    ('guesses how many', 'desk.py', "        if w.unclear:\n", "        if False:\n", 'desk'),
    ('says done when nothing was done', 'desk.py', "    if re.search(CLAIMS, raw or said, re.I)", "    if False and re.search(CLAIMS, raw or said, re.I)", 'desk'),
    ('does not hear a correction', 'wishes.py', "    return before[:cut] + old + after[len(new):] if swaps else None", "    return task", 'wishes'),
    ('chooses for the person', 'desk.py', "        if choice := wishes.open_choice(text, places):", "        if choice := None:", 'desk'),
    ('unused words are not named', 'desk.py', "    if left and (s.new or", "    if False and (s.new or", 'desk'),
    ('the order of the sentence does not count', 'desk.py', "        return before and f'the user wants something else", "        return None and f'the user wants something else", 'desk'),
    ('both of two when one is enough', 'desk.py', "        if w.either and s.new:\n", "        if False:\n", 'desk'),
    ('fetches from where no arm is', 'wishes.py', "    if taken_from:\n        needed, allowed, loose, wanted, drives = [], set(), [], set(), []\n", "", 'wishes'),
    ('a stop is not heard', 'wishes.py', "    if any(re.search(STOP, c, re.I)", "    if False and any(re.search(STOP, c, re.I)", 'wishes'),
    ("my orders are everybody's", 'mentions.py', "        found = [o for o in found if not by or o.by == by]\n        if not by:", "        if not by:", 'mentions'),
    ('分別 rules it out', 'wishes.py', "(?<![分特各個])別(?!人|的)", "別(?!人|的)", 'wishes'),
    ('a list for what nobody can do', 'desk.py', "not self.meant and not re.search(CANNOT, self.task)", "not self.meant", 'desk'),
    ('not needed is a stop', 'desk.py', " or re.search(NOT_NEEDED, s.task) else None", " else None", 'desk'),
    ('the door does not matter', 'desk.py', "    elif there:  ", "    elif False:  ", 'desk'),
    ('not yet is a failure', 'mentions.py', "(?<![還尚])沒有?(?:做成", "沒有?(?:做成", 'desk'),
    ('the last word does not count', 'foreman.py', "        if self.stops != stops:\n            raise", "        if False:\n            raise", 'foreman'),
    ('a stop while the book is written is lost', 'foreman.py', "                if self.stops == stops:\n                    self.cell.resume()", "                if True:\n                    self.cell.resume()", 'foreman'),
    ('a typed stop waits for the arm', 'desk.py', "        if word == 'stop':\n            self.say", "        if word:\n            self.say", 'desk'),
    ('the page gets the whole book', 'foreman.py', "self.book.rows(LATEST)", "self.book.rows()", 'foreman'),
    ('pressed before the stop, but its turn comes later', 'foreman.py', "        \"\"\"Do the order that was asked about again, then the others\"\"\"\n        stops = self.stops                   # said before this was pressed, not before its turn comes\n        with self._person:\n", "        \"\"\"Do the order that was asked about again, then the others\"\"\"\n        with self._person:\n            stops = self.stops\n", 'foreman'),
    ('cancelled while he looks', 'foreman.py', "if self.cell.halted or not self.book.start_next(o):", "if not self.book.start(o.id):", 'foreman'),
    ('two refills at the same moment', 'triggers.py', "        with self._one: ", "        if True: ", 'triggers'),
    ('reading while others write', 'book.py', "others may write into the book while it is read\"\"\"\n        with self._changed:", "others may write into the book while it is read\"\"\"\n        if True:", 'desk'),
    ('the model is not told what is wanted', 'desk.py', "        elif w.allowed or w.drives: ", "        elif False: ", 'desk'),
    ('what only the model has understood gets lost', 'desk.py', "    if 0 < len(s.heard) < 4 and not s.asks:", "    if False:", 'desk'),
    ('no word about a twin', 'desk.py', "        lines.append(twins(s))\n", "", 'desk'),
    ('a drive before its turn', 'desk.py', "            return too_early((None, pid), w.steps) or None\n", "            return None\n", 'desk'),
    ('a delivery before its turn', 'desk.py', "        if early := too_early((thing, pid), w.steps):\n", "        if early := None:\n", 'desk'),
    ('any sentence with the word go on', 'desk.py', "return bool(re.fullmatch(GO_ON, text, re.I))", "return bool(re.search(GO_ON, text, re.I))", 'desk'),
    ('the names of people do not count in a question', 'desk.py', "and (not whose or o.by in whose)]\n    there", "]\n    there", 'desk'),
    ('stop waits for a free connection', 'page.js', "  others.abort();\n", "", 'page'),
    ('an order pressed again is a new one', 'page.js', "ref: unsure[same]}", "ref: String(Math.random())}", 'page'),
    ('the page gives up after 5 s', 'page.js', "done, 60);", "done, 5);", 'page'),
    ('a short answer is a sentence of its own', 'desk.py', "        whole = asked and asked.whole(text)\n", "        whole = None\n", 'followup'),
    ('anybody may answer', 'desk.py', "self.asked.pop(by, None)", "(self.asked.popitem()[1] if self.asked else None)", 'followup'),
    ('a question is open for ever', 'followup.py', "        if time.monotonic() - self.at > SECONDS:\n", "        if False:\n", 'followup'),
    ('neither of them cancels all', 'desk.py', "followup.NEVER_MIND if '要取消哪一張' in answer else f'{followup.NEVER_MIND}|{followup.NEITHER}'", "followup.NEVER_MIND", 'followup'),
    ('no, that is wrong: nothing happens', 'desk.py', "            questions = questions + self._read_back()\n", "            pass\n", 'followup'),
    ('no, that is wrong: one more is written down', 'followup.py', "                return become(same_thing, spot=spots[0])\n", "                return None\n", 'followup'),
    ('no, and the other thing of the two', 'followup.py', "if same_place and (not same_thing or re.search('的(?:應該)?是', rest)):", "if same_place and not same_thing:", 'followup'),
    ('wrong, but what: forgotten', 'followup.py', "Back(WHAT_IS_WRONG, [corrected(orders, places, which_one, plain=True)])", "Back(WHAT_IS_WRONG, [])", 'followup'),
    ('wrong, and one of the two is taken', 'followup.py', "            return Back(*which_one(found, words))\n", "            found = found[:1]\n", 'followup'),
    ('a question is taken for a correction', 'followup.py', "        if _commands(rest, places) - {'change'} or", "        if", 'followup'),
    ('two instead of one: both are added', 'followup.py', "f'再送 {n - len(orders)} 個", "f'再送 {n} 個", 'followup'),
    ('simplified characters', 'words.py', "text.translate(SIMPLIFIED)", "text", 'followup'),
    ('stop in simplified characters, typed', 'desk.py', "        word = self._without_model(tidy(text, self.foreman.cell.site.places))\n", "        word = self._without_model(text)\n", 'desk'),
    ('an error ends the keyboard', 'desk.py', "        except Exception as e:  # noqa: BLE001 - a mistake in the program\n            traceback.print_exc()\n            return f'", "        except KeyboardInterrupt as e:\n            return f'", 'desk'),
    ('another command is taken for an answer', 'followup.py', "        if _commands(words, places) - {kind} or w.needed or w.loose or w.drives:\n", "        if False:\n", 'followup'),
    ('all of them means all orders', 'followup.py', "            meant = mentions.which(words, listed, places, by=by)\n", "            return None\n", 'followup'),
    ('a made-up name is refused for ever', 'desk.py', "            return left[0] if len(left) == 1 else (t, pid)\n", "            return t, pid\n", 'desk'),
    ('a made-up name is guessed', 'desk.py', "            return left[0] if len(left) == 1 else (t, pid)\n", "            return left[0] if left else (t, pid)\n", 'desk'),
    ('a name the user has made up is replaced', 'desk.py', "        if (t is None) != (pid is None) and str(thing if t is None else place) not in self.task:\n", "        if (t is None) != (pid is None):\n", 'desk'),
    ('a changed order is not urgent any more', 'desk.py', "urgent=self.wish.urgent or was_urgent[i]", "urgent=self.wish.urgent", 'desk'),
    ('the old one stays as well', 'desk.py', "                self.foreman.cancel(old.id, by=self.by)\n", "", 'desk'),
    ('another thing is brought back', 'desk.py', "            if w.taken_from:\n                return f'there is no arm", "            if False:\n                return f'there is no arm", 'desk'),
    ('five are not two and one', 'wishes.py', "        if parts_of_it and sum(count.get(p, 1) for p in parts_of_it) != _value(words):\n", "        if False:\n", 'wishes'),
    ('after the cup means the cup as well', 'wishes.py', "    text = re.sub(WHEN_DONE, '然後', text)\n", "", 'wishes'),
    ('the cancelled one is cancelled', 'words.py', "(?!錯|[掉過了]*的(?!\\s*就?是))", "", 'mentions'),
    ('the last one, whichever that is', 'mentions.py', "            return Meant([*at_the_end, *last], False)\n", "            return Meant(last, True)\n", 'mentions'),
    ('who ordered it is not told', 'desk.py', "for n in numbers if len(numbers) == 1 and n in s.book.orders)", "for n in [])", 'desk'),
    ('taken while the vehicle still turned: not done', 'foreman.py', "            elif o.loaded and self._stands_at(o.place):\n", "            elif False:\n", 'foreman'),
    ('gone on the way counts as taken', 'foreman.py', "            elif o.loaded and self._stands_at(o.place):\n", "            elif o.loaded:\n", 'foreman'),
    ('one on the floor, a new one on the table', 'foreman.py', "(o.loaded or o.thing not in self.cell.see('table'))", "o.thing not in self.cell.see('table')", 'foreman'),
    ('stopped while it turned: a second one', 'foreman.py', "if o.loaded and self._stands_at(o.place):           #", "if o.arrived and self._stands_at(o.place):  #", 'foreman'),
    ('taken off on the way: still counts as loaded', 'foreman.py', "                self.book.gone(o.id)\n", "                pass\n", 'foreman'),
    ('bare numbers', 'words.py', "_commas(_counted(text, names_of(places)), names_of(places))", "_commas(text, names_of(places))", 'wishes'),
    ('a list with amounts', 'wishes.py', "|({THING}\\s*{AMOUNT})\\s*、\\s*(?={item}\\s*(?:{AMOUNT})?\\s*(?:$|[，。；、！]))', r'\\1\\2\\3 和 '", "', r'\\1\\2 和 '", 'wishes'),
    ('tries again although a machine is broken', 'foreman.py', "or self.problem() or not still_there():", "or not still_there():", 'foreman'),
    ('tries again although it is gone', 'foreman.py', "or self.problem() or not still_there():", "or self.problem():", 'foreman'),
    ('tries again after a stop', 'foreman.py', "if not self.tried or self.cell.halted or", "if not self.tried or", 'foreman'),
    ('tries again although the arm has not moved', 'foreman.py', "if not self.tried or self.cell.halted or", "if self.cell.halted or", 'foreman'),
    ('never tries again', 'foreman.py', "            self.say(f'[工頭] {e}。東西還在原來的地方，再試一次')\n", "            raise\n", 'foreman'),
    ('a space is no comma', 'words.py', "_commas(_counted(text, names_of(places)), names_of(places))", "_counted(text, names_of(places))", 'combinations'),
    ('English words without spaces', 'words.py', "re.sub(edge, ' ', part, flags=re.I)", "part", 'wishes'),
    ('two cups, and two bottles nobody asked for', 'wishes.py', "            if t in spent and not re.search('一樣|同樣', clause):", "            if False:", 'wishes'),
    ('one more is not one more', 'wishes.py', "if (t, g) in allowed and re.search(ONE_MORE, word + clause, re.I) else 0", "if False else 0", 'wishes'),
    ('the last two words mean it is done', 'mentions.py', "r'\\1', re.sub(POLITE, r'\\1', text), flags=re.I)", "r'\\g<0>', re.sub(POLITE, r'\\1', text), flags=re.I)", 'combinations'),
    ('before that, the other one: order', 'wishes.py', "    text = turned_round(text, any_name)", "    text = text", 'combinations'),
    ('before that, in the book', 'mentions.py', "clauses(turned_round(task, names_of(places)))", "clauses(task)", 'mentions'),
    ('two and two: an error', 'wishes.py', "next(iter(said.values()), '') or next((OBJECTS[t][2][0] for t, _ in count if t), '幾個')", "next(iter(said.values()))", 'wishes'),
    ('their orders are all orders', 'mentions.py', "and (not whose or o.by in whose)]\n    if re.search(MINE", "]\n    if re.search(MINE", 'combinations'),
    ('goes on although more was said', 'desk.py', "        re.fullmatch(ALL_CLEAR, c, re.I) and not _named", "        not _named", 'desk'),
    ('goes on although a hand is still in there', 'desk.py', "[還尚不別等先但再在裡壞掉卡撞倒破漏痛夾]", "[不別等先但再]", 'desk'),
    ('does not say that it still stands', 'desk.py', "        if paused and '說「繼續」' not in answer:", "        if False:", 'desk'),
    ('goes on in no other words', 'desk.py', "'go_on' if len(bare) <= LONGEST and goes_on(bare, self.foreman.cell.site.places) else None", "None", 'desk'),
    ('a question is a call to go on', 'desk.py', "not re.search('[嗎呢?？]', text) and all(", "all(", 'desk'),
    ('whether it will stop is a stop', 'wishes.py', "|會(?![議不])[^，。；]*嗎'", "'", 'no_request'),
    ('when it will come is a wish', 'wishes.py', "|[什甚]麼時候|何時|幾點(?!心)", "", 'wishes'),
    ('what comes next is a stop', 'wishes.py', "(?:等一下|等等)(?!{WHAT_NEXT})", "(?:等一下|等等)", 'wishes'),
    ('which one comes first is a wish', 'mentions.py', "哪[些幾一]?[張單]", "哪[些幾]?[張單]", 'desk'),
    ('does not ask where when the model has done nothing', 'desk.py', " or not s.heard) and not", ") and not", 'desk'),
    ('the person goes, and the vehicle is sent', 'wishes.py', "if person := re.search(A_PERSON, clause):", "if person := None:", 'no_request'),
    ('who brings it is taken for a thing', 'wishes.py', "[{CARRY}](?!.*{THING})', clause", "[{CARRY}]', clause", 'desk'),
    ('once more, but not the cancelled one', 'mentions.py', "    if back or re.search(WAS_CANCELLED, task):", "    if back:", 'desk'),
    ('all the later ones first', 'mentions.py', "        elif kind == 'first' and len(found.orders) > 1 and not numbers(words)[0] and", "        elif False and", 'desk'),
    ('does not say what it can do', 'desk.py', "        if re.search(ABLE, text) and not", "        if False and not", 'desk'),
    ('a guess is told as an answer', 'desk.py', "('我只知道單子的狀況：' if s.guessed else '')", "('' if s.guessed else '')", 'desk'),
    ('a direction is a place', 'desk.py', " and not re.match(wishes.NOT_A_PLACE, place):", ":", 'desk'),
    ('a sentence of any length', 'desk.py', "        if len(text) > LONGEST:\n", "        if False:\n", 'desk'),
    ('words that can be read in endless ways', 'desk.py', "|[多感謝]|麻煩|", "|[多感]?謝謝?|麻煩|", 'desk'),
    ('does not do it, where it does not know', 'desk.py', "('這個我不知道' if re.search('[嗎?？]', s.task) else '這個我還不會做')", "'這個我還不會做'", 'desk'),
    ('only asking is a wish', 'wishes.py', "        elif asks(clause):\n            tells(clause)\n            continue\n", "", 'no_request'),
    ('what has happened is a wish', 'wishes.py', " and not _ruled_out(clause) and re.search(f'{WAS}|{JUST_SAYS}', clause):", " and False:", 'no_request'),
    ('where it is is where it goes', 'wishes.py', "        if not empty and not where and remarks(clause,", "        if False and remarks(clause,", 'no_request'),
    ('whatever the arm does, the thing goes to the arm', 'wishes.py', "[g for g in found if re.search(TO_THE_ARM.replace('ARM', names_of(arm)), text, re.I)]", "found", 'no_request'),
    ('goes and fetches it, without an arm', 'wishes.py', "            if not re.search(TO_SOMEBODY, clause):", "            if False:", 'no_request'),
    ('gives the cup at the door to nobody', 'wishes.py', "            if not re.search(TO_SOMEBODY, clause):", "            if True:", 'no_request'),
    ('a cup for the charger, when nobody said so', 'desk.py', " and '充電' not in s.name(pid)):", "):", 'no_request'),
    ('spoken to the arm is a drive to the arm', 'desk.py', "not (w.unsure or w.allowed) and not (s.question", "not w.unsure and not (s.question", 'no_request'),
    ('tidied up is taken off the vehicle', 'wishes.py', "車子?上.*收[起好]|(?:[到回]|(?<=[放擺拿送搬移])去)", "收[起好]|(?:[到回]|(?<=[放擺拿送搬移])去)", 'no_request'),
    ('go to the table is taken off the vehicle', 'wishes.py', "(?:[到回]|(?<=[放擺拿送搬移])去)\\S{0,3}桌(?!子?旁?邊)", "[到去回]\\S{0,3}桌", 'no_request'),
    ('unloaded by an arm that shall not move', 'wishes.py', "    if re.search(r'手臂[^，。；]{0,3}(?:不用|不必|不要|別|先不)動', task):", "    if False:", 'no_request'),
    ('the cup that stands at the shelf goes to the shelf', 'wishes.py', "            by_hand.update(_stands_at(clause, places) if not goals else ())", "            pass", 'no_request'),
    ('a cup for the charger, where the vehicle goes', 'wishes.py', "                by_hand.update(g for g in goals if g not in alone)\n", "", 'no_request'),
    ('there are two at the door is no place to fetch from', 'wishes.py', "        or re.match(HAS_ONE, text[end:], re.I) or re.search(rf'{THING}.*", "        or re.search(rf'{THING}.*", 'no_request'),
    ('the lid of a cup is a cup', 'wishes.py', "    task = re.sub(rf'{THING}(?:\\s*[和跟與及、]\\s*{THING})*\\s*的\\s*(?={ABOUT_IT})', '', task, flags=re.I)\n", "", 'wishes'),
    ('a coaster is a cup', 'words.py', "')(?![墊蓋架套刷塞])'", "')'", 'wishes'),
    ('put away is sent to the door', 'wishes.py', "(other_work(clause) or re.search(PUT_AWAY, clause))", "other_work(clause)", 'no_request'),
    ('soon off work is later', 'wishes.py', "(?<!快)(?<!快要)(?<!趕著)(?<!準備)[上下]班", "[上下]班", 'no_request'),
    ('because of tomorrow is tomorrow', 'wishes.py', "    task = re.sub('因為[^，。,;；]*', '', task)", "    task = task", 'no_request'),
    ('some water is some cups', 'wishes.py', "(?:一些|一堆|很多|好多)(?=\\s*(?:[^，。；\\s]{{0,3}}的|[空大小新舊]{{1,2}})?\\s*{THING}|\\s*[到去過來]|\\W*$)", "一些|一堆|很多|好多", 'no_request'),
    ('the cup at the door is a cup for the door', 'wishes.py', "            if goals or re.search(TAKES, clause) or", "            if goals or", 'no_request'),
    ('give me the cup at the door', 'wishes.py', " or re.search(rf'(?:要|給|幫)[^，。；]{{0,4}}(?:{any_name})', clause):", ":", 'no_request'),
    ('it was left at the door, bring it back', 'wishes.py', "            taken_from.update(p for t in before for p in lies.get(t, ()))", "            pass", 'no_request'),
    ('nothing to fetch, but the vehicle goes', 'wishes.py', "drives = [], set(), [], set(), []", "drives = [], set(), [], set(), drives", 'no_request'),
    ('that cup at the door is for the door', 'wishes.py', " and (not re.match(rf'{THAT_ONE}\\s*{WHAT_KIND}{THING}', text[end:], re.I) or re.search(TO_IT, text[:start]))", "", 'no_request'),
    ('an empty cup is no cup', 'wishes.py', "|[空大小新舊髒破紅藍綠黃黑白]{1,2}色?)?", ")?", 'no_request'),
    ('goes there for papers, and brings a cup', 'wishes.py', "                and not (to_the_vehicle and picks_up)\n", "\n", 'no_request'),
    ('papers at the door are an order', 'wishes.py', "        if re.search(AN_OLD_ONE, clause, re.I) and not picks_up:", "        if re.search(AN_OLD_ONE, clause, re.I):", 'no_request'),
    ('what the person brings later is where it goes', 'wishes.py', " and goals and not re.search(MYSELF, clause) ", " and goals ", 'no_request'),
    ('a cup that is for the door goes nowhere', 'wishes.py', " or re.fullmatch(r'的\\W*[吧啦喔啊呀]?\\W*', text[end:]) and re.search(IS_FOR, text[:start])", "", 'no_request'),
    ('the vehicle is not seen before 再', 'wishes.py', "    text = re.sub(rf'(自走車|車子?|機器人|(?<![回去到往來])手臂)", "    text = re.sub(rf'(自走車輛輛)", 'no_request'),
    ('I will tell you is a wish', 'wishes.py', "    text = re.sub(r'(我們?(?:會|等一下|等會兒?|待會兒?|晚點|之後)*)\\s*再(?=吩咐|交代|告訴|通知|[跟和][你它]說)', r'\\1會', text)", "    text = text", 'no_request'),
    ('whether it has arrived is a wish', 'wishes.py', "TO_KNOW = (rf'是否(?!可以|能|方便|願意)|", "TO_KNOW = (rf'", 'no_request'),
    ('whether it can is a question', 'wishes.py', "是否(?!可以|能|方便|願意)", "是否", 'no_request'),
    ('what the person tidies up comes off the vehicle', 'wishes.py', " or told and bool(re.match(r'\\s*(?:順便|並且?|然後|再)', c))", "", 'no_request'),
    ('without a pause is a stop', 'wishes.py', "|[個得]不停|不停地'", "'", 'no_request'),
    ('a shelf beside the packing area is the packing area', 'wishes.py', "|那邊|這邊|那裡|旁邊?|附近|隔壁|對面|前面|後面)?的(?!", "|那邊|這邊|那裡)?的(?!", 'no_request'),
    ('a cup delivered to the door, and the vehicle alone', 'wishes.py', "WHEN_DONE = (rf'(?![{CARRY}]完了?\\s*{THING}\\s*到)", "WHEN_DONE = (rf'", 'wishes'),
    ('goes to everybody who is somewhere', 'wishes.py', "(for_people if with_them else set())", "for_people", 'no_request'),
    ('goes with nobody', 'wishes.py', "(for_people if with_them else set())", "set()", 'no_request'),
    ('has stopped once is a stop', 'wishes.py', "    task = re.sub(HAS_STOPPED, '', task)\n", "", 'no_request'),
    ('on the table is back on the table', 'wishes.py', "        if not told and wants_it_back(c) and", "        if wants_it_back(c) and", 'no_request'),
    ('there is one left, two more: of what?', 'wishes.py', "        elif told and not newest and not waiting and", "        elif False and", 'no_request'),
    ('a cup that is to be tidied up is sent away', 'wishes.py', "        if things and not goals and (other_work(clause) or", "        if False and (other_work(clause) or", 'no_request'),
    ('not cancelled is cancelled', 'mentions.py', "    if says_only(clause):\n        return None\n", "", 'no_request'),
    ('shall not be changed is changed', 'mentions.py', "        return None                                    # 「第 3 張不要改送貨架」", "        pass                                    # 「第 3 張不要改送貨架」", 'no_request'),
    ('the first number of the sentence is changed', 'mentions.py', "            which_one = own\n", "            pass\n", 'no_request'),
    ('first changed elsewhere is done first', 'mentions.py', "把(?!.{1,14}?[改換]).{1,14}?(?:做", "把.{1,14}?(?:做", 'no_request'),
    ('first go and do is nothing', 'mentions.py', "(?:去(?=做|送|執行))?(?:做", "(?:做", 'no_request'),
    ('first do it for me is nothing', 'mentions.py', "\\s*(?:幫我們?|幫忙|替我|給我)?\\s*(?:去(?=", "\\s*(?:去(?=", 'no_request'),
    ('cup 3 is every cup', 'mentions.py', "    if m := re.search(THING_NUMBER, words, re.I):", "    if m := None:", 'no_request'),
    ('bottle 5 is every bottle, where 5 is a cup', 'mentions.py', "|{NTH}|{THING_NUMBER}', words, re.I):", "|{NTH}', words, re.I):", 'no_request'),
    ('what is written there is a wish', 'mentions.py', "ONLY_SAYS = rf'寫[著說]|", "ONLY_SAYS = rf'", 'no_request'),
    ('can it not be changed is not to be changed', 'mentions.py', "(?<![能可])不是?|別)(?:有|", "不是?|別)(?:有|", 'no_request'),
    ('told to the vehicle is about the vehicle', 'desk.py', "        alone = '車' in re.sub(wishes.TO_THE_VEHICLE, '', said[0])", "        alone = '車' in said[0]", 'no_request'),
    ('may be cancelled is has been cancelled', 'mentions.py', "(re.search(HAS_BEEN, plain) or re.search(IS_IT_SO, clause)) and not re.search(KINDLY, clause, re.I))", "re.search(f'{HAS_BEEN}|{IS_IT_SO}', plain))", 'no_request'),
    ('those for the door first is a new order', 'mentions.py', "(f'{AN_ORDER}|{THOSE_OF}', clause, re.I)          # 「先來", "(AN_ORDER, clause, re.I)          # 「先來", 'mentions'),
    ('done again already is done again', 'mentions.py', " or m and re.search(f'{WANTS_TO_KNOW}|已經', _clause_at(task, m.start())):", ":", 'no_request'),
    ('bottles are no bottle', 'desk.py', "re.sub(r'(?<=[a-z]{3})s$', '', str(given or '').strip(), flags=re.I)", "given", 'desk'),
]


def noticed(fault):
    name, file, right, wrong, test = fault
    with tempfile.TemporaryDirectory(prefix='fault_') as folder:
        top = Path(folder)
        (top / 'projects').mkdir()
        os.symlink(REPO / 'ai-agent', top / 'ai-agent')
        for p in ('arm_vehicle', 'any_site', 'tm5s_gazebo_pick_place', 'factory_scene'):
            os.symlink(REPO / 'projects' / p, top / 'projects' / p)
        work = top / 'projects/work_orders'
        shutil.copytree(HERE, work, ignore=shutil.ignore_patterns('records', '__pycache__', 'docs'))
        path = work / ('page' if file.endswith('.js') else 'scripts') / file
        text = path.read_text(encoding='utf-8')
        if text.count(right) != 1:
            return f'NOT APPLIED ({text.count(right)} times)'
        path.write_text(text.replace(right, wrong), encoding='utf-8')
        try:
            code = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-x', '-p', 'no:cacheprovider', f'tests/test_{test}.py', '-o', 'faulthandler_timeout=40'],
                                  cwd=work, capture_output=True, timeout=60).returncode
        except subprocess.TimeoutExpired:
            return 'noticed'                # it hangs
    return 'noticed' if code == 1 else f'MISSED (pytest {code})'


def main():
    workers, words = int(sys.argv[1]) if len(sys.argv) > 1 else 4, sys.argv[2:]
    faults = [f for f in FAULTS if not words or any(w in f[0] for w in words)]
    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(noticed, faults))
    for fault, result in zip(faults, results):
        if result != 'noticed':
            print(f'{result:28s} {fault[0]}')
    print(f"{results.count('noticed')} of {len(faults)} noticed")
    return results.count('noticed') != len(faults)


if __name__ == '__main__':
    sys.exit(main())
