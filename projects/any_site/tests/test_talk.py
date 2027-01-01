"""Starting the talk program of a site when nothing runs yet. No ROS, no Gazebo, no model."""
import importlib
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'scripts'))


def test_nothing_is_running_yet(monkeypatch, capsys):
    """ai-agent names the command of the factory scene; here it has to be the one of this site"""
    def refuse(places):
        raise RuntimeError('導航沒有在執行。請先在另一個終端機執行 projects/factory_scene/scripts/start.sh')
    monkeypatch.setitem(sys.modules, 'robot_agent.nav2_vehicle', types.SimpleNamespace(Nav2Vehicle=refuse))
    monkeypatch.setattr(sys, 'argv', ['talk.py', 'home', '去廚房'])
    monkeypatch.delitem(sys.modules, 'talk', raising=False)
    talk = importlib.import_module('talk')
    monkeypatch.setattr(talk.run_vehicle, 'make_vehicle', talk.make_vehicle)
    assert talk.run_vehicle.main() == 2
    err = capsys.readouterr().err
    assert 'projects/any_site/scripts/start.sh home' in err and 'factory_scene' not in err
    monkeypatch.delitem(sys.modules, 'talk', raising=False)
