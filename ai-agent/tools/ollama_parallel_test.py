"""How much faster do N agents at once get answers from the local Ollama? (item 8)

Sends 1, 4 and 12 identical short chat requests at the same time and prints the wall
time and throughput. Ollama on Windows (default settings) answered them almost one
after another: 1.34x at 4, 1.14x at 12 (2026-11-29).
"""
import json, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
import sys
sys.path.insert(0, __import__('os').path.join(__import__('os').path.dirname(__file__), '..'))
from robot_agent.llm import find_ollama  # noqa: E402
URL = None   # set in main(): pytest imports this file (its name matches *_test.py)


def ask(i):
    body = {'model': 'llama3.1:8b', 'stream': False, 'options': {'num_predict': 60, 'temperature': 0},
            'messages': [{'role': 'user', 'content': f'用一句話說明第 {i} 個桌面物體可以放在哪裡。'}]}
    t = time.time()
    r = urllib.request.urlopen(urllib.request.Request(URL, json.dumps(body).encode(), {'Content-Type': 'application/json'}), timeout=300)
    json.loads(r.read())
    return time.time() - t


def main():
    global URL
    URL = find_ollama() + '/api/chat'
    ask(0)  # warm up
    for n in (1, 4, 12):
        t = time.time()
        with ThreadPoolExecutor(n) as ex:
            lat = list(ex.map(ask, range(n)))
        wall = time.time() - t
        print(f'{n:2d} at once: wall {wall:.1f} s, per request {sum(lat)/n:.1f} s, throughput {n/wall:.2f} req/s', flush=True)


if __name__ == '__main__':
    main()
