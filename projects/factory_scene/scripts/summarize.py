#!/usr/bin/env python3
"""Table of the drives in the files scripts/test_places.sh writes:  summarize.py EVIDENCE.json ..."""
import json
from pathlib import Path
import sys

NAMES = {'workbench': '工作桌', 'shelf': '貨架', 'door': '門口', 'charger': '充電站', 'walls': '牆'}
LIMIT = 0.35      # m, the success criterion of docs/plan_vehicle.md


def main():
    data = [json.loads(Path(f).read_text()) for f in sys.argv[1:]]
    full = [d for x in data for d in x['drives'] if d['drive'] == 'full']
    print('| 目的地 | 趟數 | 到達 | 停車誤差（公尺） | 角度誤差 | 途中離物體最近 |\n|---|---|---|---|---|---|')
    for pid in sorted({d['to'] for d in full}, key=list(NAMES).index):
        ds = [d for d in full if d['to'] == pid]
        near = min(ds, key=lambda d: d['smallest_gap_m'])
        err = [d['true_error_m'] for d in ds]
        ok = sum(d['arrived'] and d['true_error_m'] <= LIMIT for d in ds)
        print(f"| {NAMES[pid]} | {len(ds)} | {ok} | {min(err):.2f}–{max(err):.2f} | 最多 {max(d['true_yaw_error_deg'] for d in ds):.0f}° "
              f"| {near['smallest_gap_m']:.2f} 公尺（{NAMES[near['gap_to']]}） |")
    err = [d['true_error_m'] for d in full]
    est = [d['estimate_error_mean_m'] for d in full]
    stops = [x['summary']['stop'] for x in data]
    print(f"\ndrives {len(full)}, mean parking error {sum(err) / len(err):.3f} m, worst {max(err):.3f} m, touched something "
          f"{sum(x['summary']['touched_something'] for x in data)}, position estimate off by {min(est):.3f}-{max(est):.3f} m on average, "
          f"stop: {[(s['seconds_to_stand_still'], s['metres_after_stop']) for s in stops]}")


if __name__ == '__main__':
    main()
