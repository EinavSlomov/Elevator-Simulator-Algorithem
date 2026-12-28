"""Drive the real Web UI in headless Chrome or Edge. Skipped when neither is installed."""

import json
import os
import shutil
import subprocess
import threading
import time
import urllib.request
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from elevator_sim.web import SimulationSession, create_app

connect = pytest.importorskip("websockets.sync.client").connect

APP_SCRIPTS = ("main.js", "kiosk.js", "scoreboard.js", "scene3d.js")


def _find_browser() -> str | None:
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome", "msedge"):
        if found := shutil.which(name):
            return found
    candidates = [Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")]
    for var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        root = Path(os.environ.get(var, "/nonexistent"))
        candidates.append(root / "Google/Chrome/Application/chrome.exe")
        candidates.append(root / "Microsoft/Edge/Application/msedge.exe")
    return next((str(p) for p in candidates if p.is_file()), None)


BROWSER = _find_browser()
pytestmark = pytest.mark.skipif(BROWSER is None, reason="Chrome or Edge is not installed")


class Page:
    """Minimal Chrome DevTools client for one tab."""

    def __init__(self, ws: Any) -> None:
        self._ws = ws
        self._id = 0
        self.exceptions: list[str] = []

    def command(self, method: str, **params: Any) -> dict[str, Any]:
        self._id += 1
        self._ws.send(json.dumps({"id": self._id, "method": method, "params": params}))
        while True:
            message = json.loads(self._ws.recv(timeout=30))
            if message.get("method") == "Runtime.exceptionThrown":
                self.exceptions.append(json.dumps(message["params"])[:500])
            if message.get("id") == self._id:
                assert "error" not in message, message
                return message["result"]

    def js(self, expression: str) -> Any:
        result = self.command(
            "Runtime.evaluate", expression=expression, awaitPromise=True, returnByValue=True
        )
        assert "exceptionDetails" not in result, result
        return result["result"].get("value")

    def wait(self, expression: str, timeout_s: float = 20.0) -> None:
        deadline = time.monotonic() + timeout_s
        while not self.js(expression):
            assert time.monotonic() < deadline, (
                f"Timed out waiting for: {expression}\nPage shows: "
                + str(self.js("document.body.innerText"))[:3000]
            )
            time.sleep(0.05)

    def click(self, selector: str) -> None:
        self.js(f"document.querySelector({selector!r}).click()")

    def text(self, element_id: str) -> str:
        return self.js(f"document.getElementById({element_id!r}).textContent")

    def wait_text(self, element_id: str, part: str) -> None:
        self.wait(f"document.getElementById({element_id!r}).textContent.includes({part!r})")

    def set(self, element_id: str, value: str, event: str = "change") -> None:
        self.js(
            f"(e => {{ e.value = {json.dumps(value)};"
            f" e.dispatchEvent(new Event({event!r}, {{bubbles: true}})); }})"
            f"(document.getElementById({element_id!r}))"
        )

    def choose_file(self, element_id: str, name: str, content: str) -> None:
        self.js(
            f"(e => {{ const d = new DataTransfer();"
            f" d.items.add(new File([{json.dumps(content)}], {name!r})); e.files = d.files;"
            f" e.dispatchEvent(new Event('change')); }})(document.getElementById({element_id!r}))"
        )


class _FakeBoard(BaseHTTPRequestHandler):
    """HTTP stand-in for the ESP32: same endpoints as the firmware, always answers car 1."""

    def _reply(self, body: dict[str, Any]) -> None:
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        self._reply({"status": "ok", "algo": "esp32_optimal_dd"})

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        self._reply({"elevator_id": 1, "algo": "esp32_optimal_dd", "device_us": 50})

    def log_message(self, *_args: object) -> None:
        return None


@pytest.fixture
def board_port() -> Iterator[int]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeBoard)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


@pytest.fixture
def app_url() -> Iterator[str]:
    session = SimulationSession()
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(session=session),
            port=0,
            log_level="error",
            timeout_graceful_shutdown=1,
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started:
        assert time.monotonic() < deadline, "server did not start"
        time.sleep(0.02)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    thread.join(timeout=10)
    session.close()


@pytest.fixture
def page(tmp_path: Path) -> Iterator[Page]:
    profile = tmp_path / "browser"
    process = subprocess.Popen(
        [
            str(BROWSER),
            "--headless=new",
            "--remote-debugging-port=0",
            "--remote-allow-origins=*",
            f"--user-data-dir={profile}",
            "--window-size=1500,900",
            "--no-first-run",
            "--use-angle=swiftshader",
            "--enable-unsafe-swiftshader",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        port_file = profile / "DevToolsActivePort"
        deadline = time.monotonic() + 20
        while not (port_file.is_file() and port_file.read_text().strip()):
            assert time.monotonic() < deadline, "browser did not start"
            time.sleep(0.05)
        port = port_file.read_text().split()[0]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json") as response:
            targets = json.load(response)
        ws_url = next(t for t in targets if t["type"] == "page")["webSocketDebuggerUrl"]
        with connect(ws_url, max_size=None) as ws:
            tab = Page(ws)
            yield tab
            tab.command("Browser.close")
        process.wait(timeout=15)
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=15)


def _uncovered_lines(page: Page) -> dict[str, tuple[int, list[int]]]:
    """Return ``{script: (code line count, lines never executed)}`` for the app's scripts."""
    report = {}
    for script in page.command("Profiler.takePreciseCoverage")["result"]:
        name = script["url"].rsplit("/", 1)[-1]
        if name not in APP_SCRIPTS:
            continue
        source = page.command("Debugger.getScriptSource", scriptId=script["scriptId"])[
            "scriptSource"
        ]
        hit = bytearray(b"\x01" * len(source))
        ranges = [r for fn in script["functions"] for r in fn["ranges"]]
        for r in sorted(ranges, key=lambda r: r["startOffset"] - r["endOffset"]):
            size = r["endOffset"] - r["startOffset"]
            hit[r["startOffset"] : r["endOffset"]] = bytes([r["count"] > 0]) * size
        offset, total, missed = 0, 0, []
        for number, line in enumerate(source.splitlines(keepends=True), start=1):
            code = [i for i, ch in enumerate(line, offset) if ch.isalnum()]
            offset += len(line)
            if code and not line.lstrip().startswith("//"):
                total += 1
                if not any(hit[i] for i in code):
                    missed.append(number)
        report[name] = (total, missed)
    return report


def test_every_panel_of_the_web_ui(page: Page, app_url: str, board_port: int) -> None:
    page.command("Runtime.enable")
    page.command("Page.enable")
    page.command("Debugger.enable")
    page.command("Profiler.enable")
    page.command("Profiler.startPreciseCoverage", callCount=True, detailed=True)
    # Record downloads instead of saving files
    page.command(
        "Page.addScriptToEvaluateOnNewDocument",
        source="window.saved = {}; HTMLAnchorElement.prototype.click = function () {"
        " window.saved[this.download] = fetch(this.href).then(r => r.text()); };",
    )
    page.command("Page.navigate", url=app_url)
    page.wait("document.readyState === 'complete' && !!document.getElementById('ws-status-dot')")
    page.wait("document.getElementById('ws-status-dot').classList.contains('connected')")
    page.wait("document.getElementById('scene-placeholder').classList.contains('hidden')")
    page.wait("document.querySelectorAll('#benchmark-algo-list .algo-check-row').length === 5")
    page.wait("document.getElementById('config-json-editor').value.length > 100")

    _check_scenario_panel(page)
    _check_playback_and_kiosk(page)
    _check_camera_and_layout(page)
    _check_algorithms(page)
    _check_esp32(page, board_port)
    _check_benchmark_and_history(page)

    assert page.exceptions == []
    report = _uncovered_lines(page)
    assert set(report) == set(APP_SCRIPTS)
    total = sum(t for t, _ in report.values())
    missed_count = sum(len(m) for _, m in report.values())
    assert 1 - missed_count / total >= 0.9, report


def _check_scenario_panel(page: Page) -> None:
    page.click(".preset-btn[data-preset='small']")
    page.wait_text("requests-status", "Config updated")
    page.wait_text("building-subtitle", "Small Stress Tower | F0..9 | 2E")
    assert page.text("bundle-sim-label") == "Sim - Small (2E)"

    page.set("cfg-elev-count", "3")
    assert page.js("JSON.parse(document.getElementById('config-json-editor').value)")[
        "elevators"
    ]["count"] == 3
    page.click("#btn-apply-config")
    page.wait_text("building-subtitle", "| 3E |")

    page.click("#btn-regenerate-only")
    page.wait_text("requests-status", "Generated")

    page.set("config-json-editor", "{")
    page.click("#btn-apply-config")
    assert "Invalid JSON" in page.text("config-error-box")
    page.set("config-json-editor", '{"elevators": {"count": 0}}')
    page.click("#btn-apply-config")
    page.wait_text("config-error-box", "count")

    page.click("#btn-upload-requests")
    assert "Choose a .csv or .json" in page.text("config-error-box")
    page.choose_file("requests-file-input", "bad.csv", "src,target\n1,2\n")
    page.click("#btn-upload-requests")
    page.wait_text("config-error-box", "call_time")
    page.choose_file("requests-file-input", "trip.csv", "time,src,target\n1,0,5\n2,4,0\n")
    assert page.text("requests-file-name") == "trip.csv"
    page.click("#btn-upload-requests")
    page.wait_text("requests-status", "Loaded 2 uploaded requests from trip.csv")
    page.wait_text("requests-count-badge", "2 reqs")


def _check_playback_and_kiosk(page: Page) -> None:
    page.set("kiosk-src", "3")
    page.set("kiosk-target", "3")
    assert page.js("document.getElementById('kiosk-submit-btn').disabled")
    page.set("kiosk-target", "8")
    page.click("#kiosk-swap-btn")
    assert page.js("document.getElementById('kiosk-src').value") == "8"
    page.set("kiosk-pax", "2")
    page.click("#kiosk-submit-btn")
    page.wait_text("kiosk-assignment-main", "Go to Elevator #")
    assert "Floor 8 \u2192 3 (2 passengers)" in page.text("kiosk-assignment-sub")

    clock = page.text("sim-clock")
    page.click("#btn-step")
    page.wait(f"document.getElementById('sim-clock').textContent !== {clock!r}")
    page.set("select-speed", "5")
    page.click("#btn-play-pause")
    page.wait_text("btn-play-pause", "Pause")
    page.wait("document.querySelectorAll('#event-ticker li').length > 0")
    page.click("#btn-play-pause")
    page.wait_text("btn-play-pause", "Play")
    page.set("select-speed", "50")
    page.click("#btn-play-pause")
    page.wait("!document.getElementById('sim-finished-badge').classList.contains('hidden')")
    assert page.text("metric-served") == "3 / 3"
    page.click("#btn-reset-sim")
    page.wait_text("sim-clock", "t = 0.00s")


def _check_camera_and_layout(page: Page) -> None:
    for view in ("lobby", "1", ""):
        page.set("select-follow-elevator", view)
        page.js("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    page.click("#btn-reset-camera")
    for side in ("left", "right"):
        drawer = f"document.getElementById('drawer-{side}')"
        page.click(f"#btn-collapse-{side}")
        assert page.js(f"{drawer}.classList.contains('collapsed')")
        page.click(f"#btn-toggle-{side}")
        assert not page.js(f"{drawer}.classList.contains('collapsed')")
        page.js(
            f"(h => {{ const fire = (t, type, x) =>"
            f" t.dispatchEvent(new PointerEvent(type, {{clientX: x, bubbles: true}}));"
            f" fire(h, 'pointerdown', 500); fire(window, 'pointermove', 5000);"
            f" fire(window, 'pointermove', -5000); fire(window, 'pointerup', 500); }})"
            f"(document.querySelector('.drawer-resizer[data-resize={side}]'))"
        )
        assert page.js(f"{drawer}.style.width") in ("260px", "640px")
    for index in range(page.js("document.querySelectorAll('.tab-btn').length")):
        page.js(f"document.querySelectorAll('.tab-btn')[{index}].click()")
        assert page.js(
            f"(b => document.querySelector(`.tab-pane[data-drawer=${{b.dataset.drawer}}]"
            f"[data-tab-pane=${{b.dataset.tab}}]`).classList.contains('active'))"
            f"(document.querySelectorAll('.tab-btn')[{index}])"
        )


def _check_algorithms(page: Page) -> None:
    page.set("select-allocator", "scan")
    page.wait_text("badge-active-allocator", "SCAN")
    page.click("#btn-upload-plugin")
    assert "Choose a .py" in page.text("plugin-error-box")
    page.choose_file("plugin-file-input", "broken.py", "x = 1\n")
    page.click("#btn-upload-plugin")
    page.wait("document.getElementById('plugin-error-box').textContent.length > 0")
    page.choose_file("plugin-file-input", "mine.py", "def allocate(r, b):\n    return 0\n")
    page.click("#btn-upload-plugin")
    page.wait("document.getElementById('select-allocator').value === 'upload_mine'")


def _check_esp32(page: Page, board_port: int) -> None:
    page.set("esp32-transport", "ble_uart")
    assert page.js("document.getElementById('esp32-wifi-fields').classList.contains('hidden')")
    page.set("esp32-transport", "wifi_http")
    page.set("esp32-host", "127.0.0.1")

    page.set("esp32-port", "0")
    page.click("#btn-connect-esp32")
    page.wait_text("plugin-error-box", "port")

    page.set("esp32-port", str(board_port))
    page.click("#btn-connect-esp32")
    page.wait_text("esp32-status-pill", "Connected")
    page.wait("document.getElementById('select-allocator').value === 'esp32'")
    page.click("#kiosk-submit-btn")
    page.wait_text("esp32-telemetry-line", "Hits: 1 | Fallbacks: 0")
    assert "Elevator #1" in page.text("kiosk-assignment-main")

    page.set("esp32-port", "1")  # nothing listens here
    page.click("#btn-connect-esp32")
    page.wait_text("esp32-status-pill", "Fallback Mode")


def _check_benchmark_and_history(page: Page) -> None:
    rows = "document.querySelectorAll('#history-tbody input[type=checkbox]').length"
    boxes = "document.querySelectorAll('#benchmark-algo-list input[type=checkbox]')"
    page.js(f"{boxes}.forEach(b => {{ if (b.checked) b.click(); }})")
    page.click("#btn-run-benchmark")
    page.wait_text("toast-banner", "Select at least one algorithm")

    page.js(f"[...{boxes}].slice(0, 2).forEach(b => b.click())")
    page.js(
        "(i => { i.value = 'My, label'; i.dispatchEvent(new Event('input')); })"
        "(document.querySelector('.algo-label-input'))"
    )
    page.click("#btn-run-benchmark")
    page.wait_text("benchmark-status", "Benchmarked 2 algorithms")
    assert "Winner:" in page.text("benchmark-takeaway")
    assert page.js(rows) == 2

    page.set("benchmark-run-mode", "batch")
    presets = "document.querySelectorAll('#benchmark-batch-presets input')"
    page.js(f"{presets}.forEach(b => {{ b.checked = false; }})")
    page.click("#btn-run-benchmark")
    page.wait_text("toast-banner", "Select at least one preset")
    page.js(f"[...{presets}].find(b => b.value === 'small').checked = true")
    page.click("#btn-run-benchmark")
    page.wait_text("benchmark-status", "Saved 2 runs")
    assert page.js(rows) == 4

    page.click(".sim-name-editable")
    page.js(
        "(i => { i.value = 'Renamed'; i.dispatchEvent(new KeyboardEvent('keydown',"
        " {key: 'Enter'})); })(document.querySelector('.sim-name-inline-input'))"
    )
    page.click(".sim-name-editable")
    page.js(
        "document.querySelector('.sim-name-inline-input')"
        ".dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}))"
    )
    page.set("history-filter-sim", "renamed", "input")
    assert page.js(rows) == 1
    page.set("history-filter-sim", "", "input")
    page.set("history-filter-algo", "zzz", "input")
    assert "No matching saved runs" in page.text("history-tbody")
    page.set("history-filter-algo", "", "input")

    page.click("#btn-history-deselect-all")
    assert page.text("history-selected-count") == "0 selected"
    assert page.js("document.getElementById('btn-export-selected-csv').disabled")
    page.click("#btn-history-select-all")
    page.click("#history-tbody input[type=checkbox]")
    assert page.text("history-selected-count") == "3 selected"
    page.click("#history-tbody input[type=checkbox]")

    page.click("#btn-export-selected-csv")
    csv_text = page.js("window.saved['selected_comparison.csv']")
    assert csv_text.startswith("sim_name,") and '"My, label"' in csv_text
    page.click("#btn-export-selected-json")
    exported = json.loads(page.js("window.saved['selected_comparison.json']"))
    assert exported["row_count"] == 4
    page.click("#btn-export-comparison-bundle")
    page.wait("'comparison_bundle.zip' in window.saved")

    page.click("#history-tbody .row-del-btn")
    assert page.js(rows) == 3
    page.click("#btn-history-clear")
    assert page.text("saved-runs-badge") == "0"
