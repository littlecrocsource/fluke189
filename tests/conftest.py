"""Keep every test away from real serial ports, so a cable that is plugged in is never opened."""
import pytest


@pytest.fixture(autouse=True)
def no_real_ports(monkeypatch):
    monkeypatch.setattr("meterview.link.ports", lambda: [])
    monkeypatch.setattr("meterview.app.ports", lambda: [])
