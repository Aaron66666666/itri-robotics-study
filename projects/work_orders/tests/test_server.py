"""The interface of the page and for other programs, asked over a real connection"""
import csv
import http.client
import io
import json

import pytest

from book import DONE, WAITING
import server as server_module


class Desk:
    """In the place of the language model"""

    def hear(self, text, by=''):
        return f'{by} 說了 {text}'


@pytest.fixture
def web(shop):
    s = server_module.Server(shop.foreman, Desk(), port=0)
    s.begin()

    def ask(method, path, body=None, raw=None, **headers):
        c = http.client.HTTPConnection('127.0.0.1', s.port, timeout=5)
        data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
        kind = {'Content-Type': 'application/json'} if data is not None else {}
        c.request(method, path, body=data, headers={**kind, **{k.replace('_', '-'): v for k, v in headers.items()}})
        r = c.getresponse()
        text = r.read()
        c.close()
        return r.status, json.loads(text) if 'json' in r.getheader('Content-Type', '') else text.decode(), dict(r.getheaders())
    yield ask
    s.end()


def test_give_an_order_and_follow_it(web, shop):
    status, got, _ = web('POST', '/orders', {'thing': 'cup', 'place': 'door', 'by': 'WMS', 'ref': 'PO-7', 'urgent': True})
    assert status == 201 and got['id'] == 1 and got['state'] == WAITING and got['urgent'] and got['via'] == 'api'
    assert web('GET', '/orders/1')[1]['ref'] == 'PO-7'
    shop.work()
    assert web('GET', '/orders/1')[1]['state'] == DONE and [o['id'] for o in web('GET', '/orders')[1]] == [1]


def test_another_program_has_the_port(shop):
    s = server_module.Server(shop.foreman, Desk(), port=0).begin()
    with pytest.raises(RuntimeError, match=f'{s.port}.*--port'):
        server_module.Server(shop.foreman, Desk(), port=s.port)
    s.end()


def test_a_second_address(shop):
    """Under WSL, the browser of Windows needs the address of WSL; everything else stays closed"""
    s = server_module.Server(shop.foreman, Desk(), port=0, also=('127.0.0.2', '203.0.113.7')).begin()          # the last one is not ours

    def status(address, host):
        c = http.client.HTTPConnection(address, s.port, timeout=5)
        c.request('GET', '/state', headers={'Host': host})
        r = c.getresponse()
        r.read(), c.close()
        return r.status
    assert s.urls == [f'http://localhost:{s.port}', f'http://127.0.0.2:{s.port}']
    assert status('127.0.0.2', f'127.0.0.2:{s.port}') == status('127.0.0.1', f'localhost:{s.port}') == 200
    assert status('127.0.0.2', f'example.com:{s.port}') == status('127.0.0.2', f'203.0.113.7:{s.port}') == 403
    s.end()


def test_chinese_names_are_good_as_well(web, shop):
    assert web('POST', '/orders', {'thing': '杯子', 'place': '門口'})[0] == 201
    assert web('POST', '/orders', {'place': '充電站'})[0] == 201
    assert [(o.what, o.thing, o.place) for o in shop.book.orders.values()] == [('deliver', 'cup', 'door'), ('go', None, 'charger')]


def test_the_same_order_sent_twice(web, shop):
    order = {'thing': 'cup', 'place': 'door', 'by': 'WMS', 'ref': 'PO-7'}
    assert [web('POST', '/orders', order)[0] for _ in range(2)] == [201, 200] and len(shop.book.orders) == 1
    status, got, _ = web('POST', '/orders', {**order, 'place': 'shelf'})
    assert status == 409 and 'PO-7' in got['error']


@pytest.mark.parametrize('order, status, word', [
    ({'thing': 'cup', 'place': '會議室'}, 422, '會議室'), ({'thing': '椅子', 'place': 'door'}, 422, '椅子'), ({'thing': 'cup'}, 422, '地點'),
    ({'thing': 'cup', 'place': 'arm'}, 422, '手臂'), ({'thing': ['cup'], 'place': 'door'}, 422, ''), ({'thing': 'cup', 'place': 'door', 'urgent': 'no'}, 422, 'urgent'),
    ({'thing': 'cup', 'place': 'door', 'by': 'x' * 300}, 422, 'by'), ([], 400, ''), ('cup', 400, '')])
def test_orders_that_cannot_be_taken(web, shop, order, status, word):
    got = web('POST', '/orders', order)
    assert got[0] == status and word in got[1]['error'] and not shop.book.orders


def test_what_was_refused_is_written_down(web, shop):
    web('POST', '/orders', {'thing': 'cup', 'place': '會議室', 'by': 'WMS'})
    assert any('會議室' in text and 'WMS' in text for _, text in shop.foreman.log)
    line = json.loads(shop.book.file.read_text().splitlines()[-1])
    assert line['event'] == 'refused' and '會議室' in line['why'] and line['by'] == 'WMS'


def test_the_buttons(web, shop):
    for place in ('shelf', 'door', 'packing'):
        web('POST', '/orders', {'thing': 'cup', 'place': place})
    assert web('POST', '/orders/3', {'do': 'first', 'by': '林'})[0] == 200 and shop.book.waiting()[0].id == 3
    assert web('POST', '/orders/2', {'do': 'cancel', 'by': '林'})[0] == 200 and shop.book[2].state == 'cancelled'
    assert web('POST', '/orders/2', {'do': 'cancel', 'by': '林'})[0] == 409
    assert web('POST', '/orders/9', {'do': 'cancel'})[0] == 404 and web('POST', '/orders/1', {'do': 'explode'})[0] == 422
    assert web('POST', '/do', {'do': 'stop', 'by': '林'})[0] == 200 and shop.cell.halted and shop.book.paused
    assert web('POST', '/do', {'do': 'go_on', 'by': '林'})[0] == 200 and not shop.cell.halted
    shop.cell.hand_full = True
    status, got, _ = web('POST', '/do', {'do': 'go_on'})
    assert status == 409 and '看過了' in got['error']
    assert web('POST', '/do', {'do': '__init__'})[0] == 422


def test_a_sentence(web):
    assert web('POST', '/say', {'text': '把瓶子送到貨架', 'by': '林'})[1] == {'answer': '林 說了 把瓶子送到貨架'}
    assert web('POST', '/say', {'text': '  '})[0] == 422


def test_the_table(web, shop):
    web('POST', '/orders', {'thing': 'cup', 'place': 'door', 'by': '林'})
    status, text, headers = web('GET', '/orders.csv')
    row = dict(zip(*list(csv.reader(io.StringIO(text.lstrip('\ufeff'))))[:2]))
    assert status == 200 and row['東西'] == '杯子' and row['地點'] == '門口' and 'attachment' in headers['Content-Disposition']


def test_everything_the_page_shows(web):
    status, s, _ = web('GET', '/state')
    assert status == 200 and {'doing', 'needs', 'orders', 'vehicle', 'log', 'tray', 'arm'} <= set(s)
    status, s, _ = web('GET', '/site')
    assert [p['id'] for p in s['places']][:2] == ['charger', 'arm'] and s['things'] == [{'id': 'cup', 'name': '杯子'}, {'id': 'bottle', 'name': '瓶子'}]
    assert web('GET', '/')[0] == 200 and web('GET', '/page.js')[0] == 200 and web('GET', '/page.css')[0] == 200
    assert web('GET', '/../scripts/book.py')[0] == 404 and web('GET', '/nothing')[0] == 404


# ---- another page in the same browser must not be able to give orders
@pytest.mark.parametrize('headers', [{'Origin': 'http://evil.example'}, {'Origin': 'null'}, {'Host': 'evil.example'}, {'Host': 'evil.example:80'}])
def test_other_pages_cannot_give_orders(web, shop, headers):
    for path, body in (('/orders', {'thing': 'cup', 'place': 'door'}), ('/do', {'do': 'go_on'}), ('/say', {'text': '去門口'})):
        assert web('POST', path, body, **headers)[0] == 403
    assert not shop.book.orders
    if 'Host' in headers:
        assert web('GET', '/state', **headers)[0] == 403


def test_a_form_of_another_page_is_refused(web, shop):
    """A browser sends forms and plain text to any address without asking first"""
    for kind in ('application/x-www-form-urlencoded', 'text/plain', 'multipart/form-data'):
        assert web('POST', '/orders', raw=b'{"thing": "cup", "place": "door"}', Content_Type=kind)[0] == 415
    assert not shop.book.orders


def test_the_page_may_not_be_put_into_another_one(web):
    headers = web('GET', '/')[2]
    assert "frame-ancestors 'none'" in headers['Content-Security-Policy'] and "default-src 'self'" in headers['Content-Security-Policy']
    assert headers['X-Content-Type-Options'] == 'nosniff' and 'Access-Control-Allow-Origin' not in headers


def test_nonsense_does_not_hurt(web, shop):
    assert web('POST', '/orders', raw=b'{"thing": "cup"')[0] == 400
    assert web('POST', '/orders', raw=b'\xff\xfe')[0] == 400
    assert web('POST', '/orders', raw=b'[' * 30000)[0] == 400
    assert web('POST', '/orders', raw=b'x' * 200000)[0] == 413
    assert web('GET', '/orders/99999999999999999999')[0] == 404 and web('GET', '/orders/abc')[0] == 404
    assert web('DELETE', '/orders/1')[0] in (405, 501)
    assert web('GET', '/state')[0] == 200


def test_only_this_computer_can_reach_it(shop):
    s = server_module.Server(shop.foreman, Desk(), port=0)
    try:
        assert [h.server_address[0] for h in s.https] == ['127.0.0.1']
    finally:
        s.end()
