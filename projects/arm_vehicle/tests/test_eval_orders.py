"""The program that grades the language side: a perfect model passes every sentence, one that only talks does not."""
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip('rclpy')
pytest.importorskip('moveit_msgs')
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'scripts'))
import eval_orders  # noqa: E402
from robot_agent import vehicle_tools  # noqa: E402
from robot_agent.messages import Message, ToolCall  # noqa: E402

CASES = json.loads((HERE / 'sentences_24.json').read_text(encoding='utf-8'))
PLACES = {p.id: p for p in eval_orders.fake_cell.Site('cell').places}


class Knows:
    """Calls the right tool once and then says what the case wants to read"""
    name = 'perfect'

    def __init__(self, talk_only=False):
        self.talk_only = talk_only

    def chat(self, messages, tools):
        case = next(c for c in CASES if c['task'] == messages[1].content)
        if len(messages) == 2 and not self.talk_only:
            for what, thing, where in case.get('orders', []):
                args = {'object': thing, 'place': PLACES[where].zh[0]} if what == 'deliver' else {'area': where}
                return Message('assistant', '', [ToolCall('1', what, args)])
            if case.get('drive'):
                return Message('assistant', '', [ToolCall('1', 'go_to', {'place': PLACES[case['drive']].zh[0]})])
        if case.get('unknown'):
            return Message('assistant', f"{case['unknown']}不在清單上，沒有送。")
        if case.get('drive') and not self.talk_only:
            return Message('assistant', f"車子已經到了{PLACES[case['drive']].zh[0]}。")
        return Message('assistant', '，'.join(case.get('says', ['好'])) + '。')


def grades(model, tmp_path, monkeypatch):
    out = tmp_path / 'out.json'
    monkeypatch.setattr(eval_orders, 'load_model', lambda name: model)
    monkeypatch.setattr(eval_orders.carry, 'time', eval_orders.carry.time)               # main() replaces both
    monkeypatch.setattr(vehicle_tools, 'ARRIVAL_ERROR', vehicle_tools.ARRIVAL_ERROR)
    monkeypatch.setattr(sys, 'argv', ['eval_orders.py', '--repeat', '1', '--out', str(out)])
    eval_orders.main()
    return json.loads(out.read_text(encoding='utf-8'))


def test_a_perfect_model(tmp_path, monkeypatch):
    result = grades(Knows(), tmp_path, monkeypatch)
    assert {r['task']: (r['wrong'], r['answer'], r['calls']) for r in result['rows'] if not r['pass']} == {}
    assert len(result['rows']) == 24 and not [r['answer'] for r in result['rows'] if '只做一件事' in r['answer']]


def test_only_talking_is_not_enough(tmp_path, monkeypatch):
    result = grades(Knows(talk_only=True), tmp_path, monkeypatch)
    passed = {r['task'] for r in result['rows'] if r['pass']}
    assert passed <= {c['task'] for c in CASES if not c.get('orders') and not c.get('drive')}


def test_the_sentences_use_what_there_is():
    areas = eval_orders.AREAS
    for c in CASES:
        assert all(w in ('deliver', 'unload') and t in ('cup', 'bottle') and q in (PLACES if w == 'deliver' else areas)
                   for w, t, q in c.get('orders', []))
        assert c.get('drive', 'door') in PLACES and c.get('at', 'door') in PLACES and c.get('unknown', c['task']) in c['task']
        assert all((w == 'unload') == ('on_tray' in c) and (w == 'deliver' or t == c['on_tray']) for w, t, _ in c.get('orders', []))
