"""Shared test setup: the second reader (sakshya_trail/vlm.py) is off unless a test turns it on, so no test ever
calls a local Ollama that happens to be running on the computer, and every test starts from a fresh state."""

import pytest

from sakshya_trail import vlm


@pytest.fixture(autouse=True)
def _second_reader_off(monkeypatch):
    monkeypatch.setenv("SAKSHYA_VLM", "off")
    vlm.reset()
    yield
    vlm.reset()
