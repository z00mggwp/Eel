"""The whole way: eel.start() opens a real browser, and the page and Python call each other. Needs Edge or Chrome."""
import http.server
import json
import subprocess
import sys
import threading

import pytest

from client import ROOT, free_port

sys.path.insert(0, str(ROOT))
from eel import chrome, edge  # noqa: E402

BROWSERS = [name for name, module in (('edge', edge), ('chrome', chrome)) if module.find_path()]
pytestmark = pytest.mark.skipif(not BROWSERS, reason='needs Edge or Chrome')


def run(tmp_path, page, code='', mode=None, extra=(), after=''):
    """Opens `page` in a browser. It ends the app with eel.report(result), which is returned."""
    web = tmp_path / 'web'
    web.mkdir()
    (web / 'index.html').write_text(page, 'utf-8')
    port = free_port()
    args = ['--headless=new', '--disable-gpu', '--no-first-run', '--no-sandbox', f'--user-data-dir={tmp_path / "profile"}', *extra]
    (tmp_path / 'main.py').write_text(f'''
import json, sys
sys.path.insert(0, {str(ROOT)!r})
import eel
eel.init({str(web)!r})
@eel.expose
def report(result):
    print("RESULT" + json.dumps(result), flush=True)
    eel.stop()
{code}
eel.start("index.html", mode={mode or BROWSERS[0]!r}, port={port}, cmdline_args={args!r})
print("AFTER START")
{after}
''', 'utf-8')
    command = [sys.executable, str(tmp_path / 'main.py')]
    try:
        r = subprocess.run(command, capture_output=True, text=True, timeout=40, encoding='utf-8')
    except subprocess.TimeoutExpired:
        # Edge on Linux sometimes hangs when it starts with a new profile; now it has one
        r = subprocess.run(command, capture_output=True, text=True, timeout=60, encoding='utf-8')
    lines = [x for x in r.stdout.splitlines() if x.startswith('RESULT')]
    assert lines, r.stdout + r.stderr
    assert 'AFTER START' in r.stdout, r.stdout + r.stderr
    return json.loads(lines[0][6:])


@pytest.mark.parametrize('mode', BROWSERS)
def test_both_directions(tmp_path, mode):
    page = '''<script src="/eel.js"></script><script>
    eel.expose(plain); function plain(a) { return a + 1; }
    eel.expose(later); async function later(a) { await new Promise(r => setTimeout(r, 50)); return a * 2; }
    eel.expose(broken); function broken() { throw new Error("no such button"); }
    eel.expose(a => a + "!", "arrow");
    (async () => {
        const out = await eel.ask()();
        try { await eel.fails()(); } catch(e) { out.push(e.errorText); }
        out.push(Object.keys(eel._call_return_callbacks).length);
        eel.report(out);
    })();
    </script>'''
    code = '''
@eel.expose
def ask():
    errors = []
    eel.broken()(lambda v: None, lambda e, stack: errors.append(e))
    out = [eel.plain(1)(), eel.later(21)(), eel.arrow("çay")(), eel.broken()()]
    return out + errors
@eel.expose
def fails():
    raise ValueError("bad value")
'''
    assert run(tmp_path, page, code, mode) == [2, 42, 'çay!', None, 'no such button', "ValueError('bad value')", 0]


def test_the_page_connects_again(tmp_path):
    page = '''<script src="/eel.js"></script><script>
    (async () => {
        const first = await eel.hello(1)();
        let lost = null;
        try { await eel.cut()(); } catch(e) { lost = e.errorText; }
        const second = await eel.hello(2)();   // sent when the connection is back
        eel.report([first, lost, second]);
    })();
    </script>'''
    code = '''
@eel.expose
def hello(n):
    return n
@eel.expose
def cut():
    import socket
    eel._websockets[0][1].stream.handler.socket.shutdown(socket.SHUT_RDWR)
'''
    assert run(tmp_path, page, code) == [1, 'The connection to Python was lost', 2]


def test_a_website_cannot_call_python(tmp_path):
    """A page from another website is opened in the same browser while the app is running."""
    page = '''<script src="/eel.js"></script><script>
    window.addEventListener("message", async e => eel.report([e.data, await eel.stolen()()]));
    const f = document.createElement("iframe");
    addEventListener("DOMContentLoaded", async () => { f.src = "http://evil.test:" + await eel.evil_port()() + "/"; document.body.append(f); });
    </script>'''

    class Evil(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = f'''<script>
            const ws = new WebSocket("ws://localhost:{self.server.target}/eel?page=x");
            ws.onopen = () => ws.send(JSON.stringify({{call: 1, name: "secret", args: []}}));
            ws.onmessage = e => parent.postMessage("GOT " + e.data, "*");
            ws.onclose = e => parent.postMessage("closed " + e.code, "*");
            </script>'''.encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html')
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            self.server.target = int(self.path[1:])
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Evil)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    code = f'''
used = []
@eel.expose
def secret():
    used.append(1)
    return "password"
@eel.expose
def stolen():
    return len(used)
@eel.expose
def evil_port():
    import urllib.request
    urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:{server.server_port}/" + str(eel._start_args["port"]), data=b""))
    return {server.server_port}
'''
    try:
        message, used = run(tmp_path, page, code, extra=['--host-resolver-rules=MAP evil.test 127.0.0.1', '--disable-features=LocalNetworkAccessChecks,BlockInsecurePrivateNetworkRequests'])
    finally:
        server.shutdown()
        server.server_close()
    assert (message, used) == ('closed 1008', 0)
