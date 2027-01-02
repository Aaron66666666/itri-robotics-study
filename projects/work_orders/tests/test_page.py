"""The page in a real browser: page_test.js presses the buttons. Skipped where there is no Chrome"""
import html
import json
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

import server as server_module
import work

CHROME = next((c for c in (shutil.which('google-chrome'), shutil.which('chromium'), '/mnt/c/Program Files/Google/Chrome/Application/chrome.exe') if c and Path(c).exists()), None)


class Desk:
    def hear(self, text, by=''):
        return f'聽到{by}說：{text}'


@pytest.fixture(scope='module')
def seen(tmp_path_factory):
    """What the page did, test by test. Nothing moves here: the foreman's thread is not started"""
    import fake_cell
    from book import Book
    from foreman import Foreman
    if not CHROME:
        pytest.skip('no Chrome on this computer')
    foreman = Foreman(Book(tmp_path_factory.mktemp('book')), fake_cell.make('charger'), say=lambda s: None)
    server = server_module.Server(foreman, Desk(), port=0, pictures={'map': {'url': '/map.png', 'x': -1.0, 'y': -1.0, 'width': 7.0, 'height': 5.0}}, also=work.address_for_windows())

    class WithTest(server.https[0].RequestHandlerClass):
        """The same page with one more script; only here"""
        gone, times = [], []

        def handle_one_request(self):
            super().handle_one_request()
            self.close_connection |= bool(self.gone)            # a program that has ended answers nobody

        def do_POST(self):  # noqa: N802
            if self.path.startswith('/test/hang'):
                time.sleep(1.5)
            if not self.gone:
                super().do_POST()

        def do_GET(self):  # noqa: N802
            if self.gone:
                return
            if self.path == '/':
                page = (server_module.PAGE / 'page.html').read_text().replace('</body>', '<script src="/test.js" defer></script></body>')
                self._send(200, page.encode(), 'text/html')
            elif self.path == '/test.js':
                self._send(200, (Path(__file__).parent / 'page_test.js').read_bytes(), 'text/javascript')
            elif self.path == '/test/fail':
                o = foreman.order('bottle', 'packing', '王')
                foreman.book.start(o.id), foreman.book.fail(o.id, '找不到路線')
                self._send(200, {})
            elif self.path == '/test/slow':                         # from now on 「繼續」 takes a second
                go_on, stop = foreman.go_on, foreman.stop
                foreman.go_on = lambda by='': (self.times.append(['go_on', time.monotonic()]), time.sleep(1.0), go_on(by=by))
                foreman.stop = lambda by='': (self.times.append(['stop', time.monotonic()]), stop(by=by))
                self._send(200, {})
            elif self.path == '/test/times':
                self._send(200, self.times)
            elif self.path == '/test/end':
                self._send(200, {})
                self.gone.append(True)
                server.end()
            else:
                super().do_GET()
    for h in server.https:
        h.RequestHandlerClass = WithTest
    server.begin()
    windows = CHROME.startswith('/mnt/')
    profile = tmp_path_factory.mktemp('profile')
    if windows:
        profile = subprocess.run(['wslpath', '-w', str(profile)], capture_output=True, text=True).stdout.strip()
    r = subprocess.run([CHROME, '--headless=new', '--disable-gpu', '--no-first-run', f'--user-data-dir={profile}', '--virtual-time-budget=60000', '--dump-dom', server.urls[-1]],
                       capture_output=True, timeout=90)
    found = re.search(r'<pre id="result">(.*?)</pre>', r.stdout.decode('utf-8', 'replace'), re.S)
    assert found, r.stderr.decode('utf-8', 'replace')[-800:]
    return json.loads(html.unescape(found.group(1)))


def test_two_presses_are_one_order(seen):
    got = seen['two_presses_are_one_order']
    assert got['orders'] == [['cup', 'shelf', False, '', 'waiting']] and got['pressed'] == 'true' and got['arm'], got


def test_urgent_and_only_a_drive(seen):
    got = seen['urgent_and_only_a_drive']
    assert got['orders'][1:] == [['bottle', 'door', True, '林', 'waiting'], [None, 'arm', False, '林', 'waiting']], got
    assert '急件' in got['first'] and not got['ticked'] and not got['arm']


def test_first_and_cancel(seen):
    got = seen['first_and_cancel']
    assert [o[4] for o in got['orders']] == ['waiting', 'waiting', 'cancelled', 'waiting'] and '取消' in got['closed'], got


def test_stop_and_go_on(seen):
    got = seen['stop_and_go_on']
    assert '需要人' in got['title'] and '喊停' in got['needs'] and got['doing'] == '停住了' and got['after'] == '工頭' and not got['lost'], got


def test_a_failed_one_again(seen):
    got = seen['a_failed_one_again']
    assert got['orders'][4:] == [['bottle', 'packing', False, '王', 'failed'], ['bottle', 'packing', False, '林', 'waiting']], got


def test_a_sentence(seen):
    assert seen['a_sentence'] == {'answer': '聽到林說：杯子送門口', 'left': ''}


def test_a_name_is_only_text(seen):
    assert seen['a_name_is_only_text'] == {'pictures': 0}


def test_the_map_shows_the_vehicle(seen):
    got = seen['the_map_shows_the_vehicle']
    assert got['image'] == '/map.png' and got['car'].startswith('translate('), got


def test_an_answer_that_gets_lost_does_not_make_two_orders(seen):
    got = seen['an_answer_that_gets_lost']
    assert '還沒有回答' in got['toast'] and got['again'] == 1 and got['then'] == 2 and '收到' in got['last'], got


def test_the_arm_needs_its_time(seen):
    """It goes back in about 10 s after 「看過了」: the page must not say before that nobody has answered"""
    got = seen['buttons_may_take_their_time']
    assert got['seconds']['go_on'] >= 30 and got['seconds']['stop'] <= 2 and '請稍等' in got['toast'], got


def test_the_stop_is_not_kept_waiting(seen):
    """A browser opens six connections to one page. Neither somebody who presses 「繼續」 eight times nor a slow answer may take them all"""
    did, when = zip(*seen['the_stop_is_not_kept_waiting'])
    assert did[:2] == ('stop', 'go_on') and did[-1] == 'stop' and when[-1] - when[1] < 0.7, [(d, round(w - when[0], 2)) for d, w in zip(did, when)]


def test_a_stop_that_does_not_arrive_is_told(seen):
    got = seen['nobody_answers']
    assert '連不上' in got['link'] and '緊急停止鈕' in got['toast'] and '最後一次' in got['doing'], got
