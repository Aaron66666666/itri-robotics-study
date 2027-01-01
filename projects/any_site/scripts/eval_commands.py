#!/usr/bin/env python3
"""The sentences of a site, graded by code, with a vehicle that only exists in memory (no Gazebo).

  eval_commands.py SITE --model MODEL [--repeat 3] [--out FILE]

"passed" is what the user reads (a false reply is replaced by code), "passed_by_model" the model's own words.
"""
import argparse
import json
from pathlib import Path

from commands import sentences, went_on
from site_data import Site
from eval_vehicle import load_model, run_case, unaided
from run_vehicle import DEFAULT_MODEL


def main():
    p = argparse.ArgumentParser()
    p.add_argument('site')
    p.add_argument('--model', default=DEFAULT_MODEL)
    p.add_argument('--repeat', type=int, default=3)
    p.add_argument('--out')
    a = p.parse_args()
    site = Site(a.site)
    model, cases, rows = load_model(a.model), sentences(site, 'fake'), []
    for rep in range(a.repeat):
        for case in cases:
            r = run_case(case, model, rep, check=True)
            del r['transcript'], r['tools']
            r['went_on'] = went_on(case, r['trips'])
            rows.append(r)
            print('ok  ' if r['pass'] else 'FAIL', r['id'], [k for k, v in r['checks'].items() if not v] or '', r['problems'] or '', '|',
                  (r['answer'] or '').replace('\n', ' '), f"(the model said: {r['said_by_model']})" if r.get('replaced') else '', flush=True)
    n = len(rows)
    summary = {'passed': f"{sum(r['pass'] for r in rows)}/{n}", 'passed_by_model': f"{sum(r.get('pass_model', r['pass']) for r in rows)}/{n}",
               'passed_by_model_unrefused': f'{sum(unaided(r) for r in rows)}/{n}', 'replaced': sum(bool(r.get('replaced')) for r in rows),
               'odd_replies': sum(bool(r['odd']) for r in rows), 'went_on': sum(r['went_on'] for r in rows),
               'failed': sorted({r['id'] for r in rows if not r['pass']}),
               'failed_by_model': sorted({r['id'] for r in rows if not r.get('pass_model', r['pass'])})}
    print('SUMMARY', json.dumps(summary, ensure_ascii=False))
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps({'site': site.id, 'model': a.model.replace(str(Path.home()), '~'), 'summary': summary, 'rows': rows},
                                          ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
