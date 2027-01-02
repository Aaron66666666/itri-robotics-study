"""The foreman's page, http://localhost:8090, and the interface through which other programs give orders.

  GET  /                 the page (page/)
  GET  /state            everything that changes: what is going on, what a person has to do, the orders, the last messages
  GET  /site             what does not change: the map, the places and the things
  GET  /orders           all orders; /orders/5 one of them; /orders.csv the table for a spreadsheet program
  POST /orders           {"thing": "cup", "place": "door", "urgent": false, "by": "WMS", "ref": "PO-7"}   without a thing: only drive there
  POST /orders/5         {"do": "cancel" | "first" | "finished", "by": "林"}
  POST /do               {"do": "stop" | "go_on" | "let_go" | "looked_at" | "at_charger", "by": "林"}
  POST /say              {"text": "把瓶子送到貨架", "by": "林"}
  POST /stock            {"place": "shelf", "thing": "cup", "left": 0, "by": "..."}
An answer that is not 2xx carries {"error": "why, in Chinese"}.

Only programs on this computer reach it: it listens at 127.0.0.1 and, under WSL, at the address by which Windows reaches WSL. A page of
somebody else, open in the same browser, could try as well; that is what the checks of Host, Origin and Content-Type are for.
"""
import json
import threading
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from carry import Trouble
from robot_agent.arm_tools import OBJECTS

PAGE = Path(__file__).resolve().parents[1] / 'page'
FILES = {'/': ('page.html', 'text/html'), '/page.js': ('page.js', 'text/javascript'), '/page.css': ('page.css', 'text/css')}
MOST = 100_000          # bytes of one request
BUTTONS = ('stop', 'go_on', 'let_go', 'looked_at', 'at_charger')


class Refused(Exception):
    def __init__(self, status, why):
        super().__init__(why)
        self.status = status


class Server:
    def __init__(self, foreman, desk, port=8090, triggers=None, pictures=None, also=()):
        """pictures: {path: bytes of a PNG}, like the map; also: more addresses of this computer"""
        self.foreman, self.desk, self.triggers, self.pictures = foreman, desk, triggers, pictures or {}
        handler = type('Handler', (Handler,), {'server_of': self})
        try:
            self.https = [ThreadingHTTPServer(('127.0.0.1', port), handler)]
        except OSError:
            raise RuntimeError(f'連接埠 {port} 有別的程式在用。請關掉它，或加上 --port 換一個號碼') from None
        self.port = self.https[0].server_address[1]
        for address in also:
            try:
                self.https.append(ThreadingHTTPServer((address, self.port), handler))
            except OSError:                     # not an address of this computer (any more)
                continue
        names = ['localhost', *(h.server_address[0] for h in self.https[1:])]
        self.urls, self.ours = [f'http://{n}:{self.port}' for n in names], {f'{n}:{self.port}' for n in (*names, '127.0.0.1')}

    def begin(self):
        for h in self.https:
            h.daemon_threads = True
            threading.Thread(target=h.serve_forever, kwargs={'poll_interval': 0.1}, daemon=True).start()
        return self

    def end(self):
        for h in self.https:
            threading.Thread(target=h.shutdown, daemon=True).start()
            h.server_close()

    # ---------- what can be asked ----------
    def get(self, path):
        book, cell = self.foreman.book, self.foreman.cell
        if path == '/state':
            return 200, self.foreman.state()
        if path == '/site':
            return 200, {'name': cell.site.name, 'places': [{'id': p.id, 'name': p.zh[0], 'en': (p.en or ('',))[0], 'x': p.x, 'y': p.y, 'yaw': p.yaw}
                                                          for p in cell.site.places],
                         'things': [{'id': t, 'name': zh[0]} for t, (_, _, zh) in OBJECTS.items()], 'map': self.pictures.get('map'),
                         'rules': self.triggers.rows() if self.triggers else {'at': [], 'refill': []}}
        if path == '/orders':
            return 200, book.rows()
        if path.startswith('/orders/'):
            return 200, self._order(path)
        raise Refused(404, '沒有這一頁')

    def _order(self, path):
        number = path.removeprefix('/orders/')
        o = next((o for o in list(self.foreman.book.orders.values()) if str(o.id) == number), None)
        if o is None:
            raise Refused(404, f'沒有第 {number[:20]} 張單')
        return {**asdict(o), 'text': self.foreman.what(o)}

    def post(self, path, d):
        def text(key, most=100, needed=False):
            v = d.get(key)
            if v is None and not needed:
                return ''
            if not isinstance(v, str) or len(v) > most or (needed and not v.strip()):
                raise Refused(422, f'{key} 要是文字，最多 {most} 個字')
            return v.strip()
        by = text('by')
        if path == '/orders':
            urgent = d.get('urgent', False)
            if not isinstance(urgent, bool):
                raise Refused(422, 'urgent 只能是 true 或 false')
            before = self.foreman.book.version
            try:
                o = self.foreman.order(text('thing'), text('place'), by=by, via=text('via') or 'api', urgent=urgent, ref=text('ref') or None)
            except LookupError as e:
                raise Refused(422, str(e.args[0])) from e
            return 200 if self.foreman.book.version == before else 201, self._order(f'/orders/{o.id}')
        if path.startswith('/orders/'):
            number, do = self._order(path)['id'], d.get('do')
            what = {'cancel': self.foreman.cancel, 'first': self.foreman.first, 'finished': self.foreman.finished}.get(do if isinstance(do, str) else None)
            if what is None:
                raise Refused(422, 'do 只能是 cancel、first 或 finished')
            what(number, by=by)
            return 200, self._order(path)
        if path == '/do':
            if d.get('do') not in BUTTONS:
                raise Refused(422, 'do 只能是 ' + '、'.join(BUTTONS))
            getattr(self.foreman, d['do'])(by=by)
            return 200, {'doing': self.foreman.doing()}
        if path == '/say':
            return 200, {'answer': self.desk.hear(text('text', 500, needed=True), by=by)}
        if path == '/stock' and self.triggers:
            left = d.get('left')
            if not isinstance(left, int) or isinstance(left, bool) or left < 0:
                raise Refused(422, 'left 要是 0 以上的整數')
            try:
                o = self.triggers.stock(text('thing'), text('place'), left, by=by)
            except LookupError as e:
                raise Refused(422, str(e.args[0])) from e
            return 200, {'order': o and o.id}
        raise Refused(404, '沒有這個功能')


class Handler(BaseHTTPRequestHandler):
    server_of, protocol_version, server_version, sys_version, timeout = None, 'HTTP/1.1', 'foreman', '', 30

    def log_message(self, *_):
        pass

    def _send(self, status, body, kind='application/json', **more):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode('utf-8', 'replace')
        self.send_response(status)
        for k, v in {'Content-Type': kind + ('' if kind.startswith('image') else '; charset=utf-8'), 'Content-Length': len(data), 'Cache-Control': 'no-store',
                     'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer',
                     'Content-Security-Policy': "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'", **more}.items():
            self.send_header(k, str(v))
        self.end_headers()
        self.wfile.write(data)

    def _answer(self, work):
        s = self.server_of
        try:
            if self.headers.get('Host', '') not in s.ours:                   # a name of somebody else that leads to this computer
                raise Refused(403, '只接受這台電腦上的網頁')
            if self.headers.get('Origin') not in (None, *(f'http://{h}' for h in s.ours)):
                raise Refused(403, '別的網站不能下指令')
            work()
        except Refused as e:
            self.close_connection = True                # what was sent along may not have been read
            self._send(e.status, {'error': str(e)}, Connection='close')
        except (ValueError, Trouble) as e:              # it is not the moment for that
            self._send(409, {'error': str(e)})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        except Exception as e:  # noqa: BLE001 - one bad request must not end the page
            self._send(500, {'error': f'{type(e).__name__}: {e}'})

    def do_GET(self):  # noqa: N802
        def work():
            path, s = self.path.split('?')[0], self.server_of
            if path in FILES:
                name, kind = FILES[path]
                self._send(200, (PAGE / name).read_bytes(), kind)
            elif path in s.pictures:
                self._send(200, s.pictures[path], 'image/png')
            elif path == '/orders.csv':
                cell = s.foreman.cell
                table = s.foreman.book.csv({t: zh[0] for t, (_, _, zh) in OBJECTS.items()}, s.foreman.place_names())
                self._send(200, table.encode(), 'text/csv', **{'Content-Disposition': f'attachment; filename="orders-{cell.site.id}.csv"'})
            else:
                self._send(*s.get(path))
        self._answer(work)

    def do_POST(self):  # noqa: N802
        def work():
            if self.headers.get('Content-Type', '').split(';')[0].strip().lower() != 'application/json':
                raise Refused(415, '要用 application/json')
            length = self.headers.get('Content-Length', '')
            if not length.isdigit() or int(length) > MOST:
                raise Refused(413, '太長了')
            try:
                d = json.loads(self.rfile.read(int(length)))
            except (ValueError, RecursionError) as e:
                raise Refused(400, '不是正確的 JSON') from e
            if not isinstance(d, dict):
                raise Refused(400, '要是一個 JSON 物件')
            self._send(*self.server_of.post(self.path.split('?')[0], d))
        self._answer(work)
