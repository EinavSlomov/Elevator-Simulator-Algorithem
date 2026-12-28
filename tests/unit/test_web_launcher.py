"""Tests for the one-click launch path (``elevator-sim-web --open``)."""

import socket

import pytest

from elevator_sim.web import __main__ as web_main


def _listening_socket() -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    return sock


def test_pick_port_keeps_free_port_and_avoids_busy_one() -> None:
    with _listening_socket() as busy:
        busy_port = busy.getsockname()[1]
        chosen = web_main.pick_port("127.0.0.1", busy_port)
        assert chosen not in (0, busy_port)
    assert web_main.pick_port("127.0.0.1", chosen) == chosen


def test_browser_opens_only_after_server_accepts(monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(web_main.webbrowser, "open", opened.append)
    with _listening_socket() as server:
        port = server.getsockname()[1]
        assert web_main.open_browser_when_ready("127.0.0.1", port, timeout_s=5.0)
    assert opened == [f"http://127.0.0.1:{port}"]
    assert not web_main.open_browser_when_ready("127.0.0.1", port, timeout_s=0.3)
    assert len(opened) == 1


def test_open_flag_serves_on_the_port_the_browser_uses(monkeypatch: pytest.MonkeyPatch) -> None:
    served: dict[str, object] = {}
    monkeypatch.setattr(web_main.uvicorn, "run", lambda *_a, **kw: served.update(kw))
    monkeypatch.setattr(web_main, "pick_port", lambda _h, _p: 8765)
    monkeypatch.setattr(
        web_main, "open_browser_when_ready", lambda _h, p: served.update(browser_port=p)
    )
    assert web_main.main(["--open"]) == 0
    assert served["port"] == served["browser_port"] == 8765
