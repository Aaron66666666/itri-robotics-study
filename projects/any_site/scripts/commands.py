"""The test sentences of a site (sites/NAME/commands.json) in the form ai-agent/eval_vehicle.py grades."""
import json

import site_data  # noqa: F401  (puts ai-agent on the path)
import vehicle_cases

WORDS = {k: getattr(vehicle_cases, k) for k in ('NO', 'ALREADY', 'FAILED', 'CUT')}


def sentences(site, kind):
    """kind: fake (the vehicle only exists in memory), gazebo, or gazebo_two (several places in one sentence)"""
    out = []
    for c in json.loads((site.dir / 'commands.json').read_text(encoding='utf-8'))[kind]:
        if isinstance(c.get('answer_any'), str):
            c['answer_any'] = WORDS[c['answer_any']]
        if 'start' in c:
            c['start'] = tuple(c['start'])
        out.append({**c, 'places': site.places})
    return out


def went_on(case, trips):
    """Drove further than it should have: after a place it did not reach, or after the user said stop"""
    return len(trips) > len(case['trips']) and bool({'unreachable', 'cut_short', 'brake_after', 'said_after'} & set(case))
