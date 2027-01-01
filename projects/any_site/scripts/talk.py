#!/usr/bin/env python3
"""ai-agent/run_vehicle.py with the places of a site: the same model, prompt, tools and safety rules.

  talk.py SITE [options of run_vehicle.py] ["去廚房" ...]
"""
import sys

from site_data import Site

site = Site(sys.argv.pop(1))

import run_vehicle  # noqa: E402  (site_data has put ai-agent on the path)


def make_vehicle(kind):
    if kind == 'fake':
        return run_vehicle.FakeVehicle(site.places)
    from robot_agent.nav2_vehicle import Nav2Vehicle
    try:
        return Nav2Vehicle(site.places)
    except RuntimeError as e:           # it names the command of the scene it was written for
        raise RuntimeError(str(e).replace('projects/factory_scene/scripts/start.sh', f'projects/any_site/scripts/start.sh {site.id}')) from e


if __name__ == '__main__':
    run_vehicle.make_vehicle = make_vehicle
    sys.exit(run_vehicle.main())
