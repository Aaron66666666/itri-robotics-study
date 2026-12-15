"""Importing a script under tools/ must not call Ollama. tools/ollama_parallel_test.py matches
pytest's *_test.py pattern, so every `python3 -m pytest` from ai-agent imported it and sent 18
chat requests to llama3.1:8b, which then held 5.9 GB of the GPU for 5 minutes (found 2026-12-15)."""
import importlib.util
import urllib.request
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"


def test_importing_the_parallel_script_sends_nothing(monkeypatch):
    calls = []

    def no_network(*a, **k):
        calls.append(a)
        raise OSError("no network in tests")
    monkeypatch.setattr(urllib.request, "urlopen", no_network)
    spec = importlib.util.spec_from_file_location("ollama_parallel_test_import", TOOLS / "ollama_parallel_test.py")
    try:
        spec.loader.exec_module(importlib.util.module_from_spec(spec))
    except Exception as e:   # before the fix: find_ollama gives up, or ask() hits the patched urlopen
        calls.append(e)
    assert calls == []
