"""What the Python side does, tested through a real connection."""
import subprocess
import sys
import time

import pytest

from client import Page, Refused, app, get, output

ADD = '@eel.expose\ndef add(a, b):\n    return a + b\n'


def test_calls_work(tmp_path):
    with app(tmp_path, ADD) as (port, _):
        page = Page(port)
        assert page.call('add', 2, 3)['value'] == 5
        answer = page.call('add', 1, None)
        assert answer['status'] == 'error' and 'TypeError' in answer['error']['errorText']


# ---------- security ----------

@pytest.mark.parametrize('origin, host', [
    ('https://evil.example', None),                       # a website the user visits
    ('http://localhost.evil.example', None),
    ('null', None),                                       # a sandboxed frame or a local file
    ('http://evil.example:{port}', 'evil.example:{port}'),  # DNS rebinding: a website that points its own name to 127.0.0.1
])
def test_other_websites_cannot_call_python(tmp_path, origin, host):
    with app(tmp_path, ADD) as (port, _):
        with pytest.raises(Refused):
            Page(port, origin=origin.format(port=port), host=host and host.format(port=port)).call('add', 2, 3)


@pytest.mark.parametrize('origin', ['http://localhost:{port}', 'http://127.0.0.1:{port}', 'http://localhost:3000', None])
def test_own_pages_and_local_development_servers_can(tmp_path, origin):
    with app(tmp_path, ADD) as (port, _):
        assert Page(port, origin=origin and origin.format(port=port)).call('add', 2, 3)['value'] == 5


def test_allowed_origins(tmp_path):
    with app(tmp_path, ADD, start='allowed_origins=["https://my.example"]') as (port, _):
        assert Page(port, origin='https://my.example').call('add', 2, 3)['value'] == 5
        with pytest.raises(Refused):
            Page(port, origin='https://evil.example').call('add', 2, 3)


# ---------- reliability ----------

def test_many_large_messages_at_once_do_not_mix(tmp_path):
    """https://github.com/python-eel/Eel/issues/536"""
    code = '@eel.expose\ndef big(i):\n    return str(i) * 400000\n'
    with app(tmp_path, code) as (port, _):
        page = Page(port)
        for i in range(8):
            page.send({'call': i, 'name': 'big', 'args': [i]})
        time.sleep(1)  # let the buffers fill up, so that the server has to send in pieces
        answers = [page.receive() for _ in range(8)]
        assert sorted(a['return'] for a in answers) == list(range(8))
        assert all(set(a['value']) == {str(a['return'])} for a in answers)


@pytest.mark.parametrize('how', ['close', 'drop'])
def test_the_app_ends_when_the_window_is_gone(tmp_path, how):
    """https://github.com/python-eel/Eel/issues/610"""
    with app(tmp_path, ADD, start='shutdown_delay=0.2') as (port, proc):
        page = Page(port)
        page.call('add', 1, 1)
        getattr(page, how)()
        proc.wait(timeout=5)


def test_js_error_is_reported_at_once(tmp_path):
    code = 'def ask():\n    t = time.time()\n    print("ANSWER", eel.js_fail()(), round(time.time() - t))\nimport time\neel.spawn(ask)'
    with app(tmp_path, code, {'a.js': 'eel.expose(js_fail);'}) as (port, proc):
        page = Page(port)
        call = page.receive()
        page.send({'return': call['call'], 'status': 'error', 'error': 'broken button', 'stack': 'at x.js:1'})
        time.sleep(0.5)
        text = output(proc)
        assert 'ANSWER None 0' in text
        assert 'broken button' in text


def test_waiting_for_js_ends_on_time(tmp_path):
    code = f'eel.init({str(tmp_path / "web")!r}, js_result_timeout=500)\nimport time\ndef ask():\n    t = time.time()\n    eel.js_slow()()\n    print("WAITED", round(time.time() - t, 1))\neel.spawn(ask)'
    with app(tmp_path, code, {'a.js': 'eel.expose(js_slow);'}) as (port, proc):
        Page(port)
        time.sleep(1.8)
        waited = float(output(proc).split('WAITED ')[1].split()[0])
        assert 0.5 <= waited < 1.5    # a busy computer needs a little longer


def test_results_nobody_asks_for_are_not_kept(tmp_path):
    """https://github.com/python-eel/Eel/pull/542"""
    code = '@eel.expose\ndef run():\n    for _ in range(50):\n        eel.js_ping()\n@eel.expose\ndef kept():\n    return len(eel._call_return_values) + len(eel._call_return_callbacks)\n'
    with app(tmp_path, code, {'a.js': 'eel.expose(js_ping);'}) as (port, _):
        page = Page(port)
        page.send({'call': 9, 'name': 'run', 'args': []})
        seen = 0
        while seen < 50:
            m = page.receive()
            if 'call' in m:
                seen += 1
                page.send({'return': m['call'], 'status': 'ok', 'value': 'x' * 100})
        time.sleep(0.2)
        assert page.call('kept')['value'] == 0


def test_a_result_can_be_collected_later(tmp_path):
    code = '@eel.expose\ndef run():\n    answer = eel.js_ping()\n    eel.sleep(0.5)\n    return answer()\n'
    with app(tmp_path, code, {'a.js': 'eel.expose(js_ping);'}) as (port, _):
        page = Page(port)
        page.send({'call': 9, 'name': 'run', 'args': []})
        call = page.receive()
        page.send({'return': call['call'], 'status': 'ok', 'value': 42})
        assert page.receive()['value'] == 42


def test_a_port_in_use_is_an_error_before_a_window_opens(tmp_path):
    with app(tmp_path, ADD) as (port, _):
        code = f'import eel, eel.browsers\neel.browsers.open = lambda *a: print("OPENED")\neel.init({str(tmp_path / "web")!r})\neel.start("index.html", port={port})'
        r = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=20, cwd=str(tmp_path),
                           env={**__import__('os').environ, 'PYTHONPATH': __import__('os').environ.get('EEL_UNDER_TEST', str(__import__('client').ROOT))})
        assert r.returncode != 0
        assert 'OPENED' not in r.stdout
        assert str(port) in r.stderr


def test_stop(tmp_path):
    """https://github.com/python-eel/Eel/issues/564"""
    code = '@eel.expose\ndef quit():\n    eel.stop()\n'
    with app(tmp_path, code, after='print("AFTER START")') as (port, proc):
        page = Page(port)
        page.send({'call': 1, 'name': 'quit', 'args': []})
        proc.wait(timeout=5)
        assert 'AFTER START' in proc.stdout.read()


def test_calls_from_another_thread(tmp_path):
    code = """
import threading
def work():
    print("THREAD", [eel.js_ping(i)() for i in range(20)], flush=True)
@eel.expose
def begin():
    threading.Thread(target=work, daemon=True).start()
"""
    with app(tmp_path, code, {'a.js': 'eel.expose(js_ping);'}) as (port, proc):
        page = Page(port)
        page.send({'call': 1, 'name': 'begin', 'args': []})
        seen = 0
        while seen < 20:
            message = page.receive()
            if 'call' in message:
                seen += 1
                page.send({'return': message['call'], 'status': 'ok', 'value': message['args'][0] * 2})
        time.sleep(0.5)
        assert f'THREAD {[i * 2 for i in range(20)]}' in output(proc)


def test_custom_routes_templates_and_headers(tmp_path):
    code = ADD + 'import bottle\nmine = bottle.Bottle()\n@mine.route("/custom")\ndef custom():\n    return "mine"\n'
    web = {'t/page.html': '{{ title }} {{ twice(4) }} {{ "<b>" }}', 'm.mjs': '1'}
    with app(tmp_path, code, web, start='app=mine, jinja_templates="t", jinja_globals={"title": "Hi", "twice": lambda x: x * 2}') as (port, _):
        assert get(port, '/custom')[2] == 'mine'
        assert get(port, '/t/page.html')[2] == 'Hi 8 &lt;b&gt;'
        status, headers, _text = get(port, '/m.mjs')
        assert (status, headers['content-type'].split(';')[0], headers['cache-control']) == (200, 'application/javascript', 'no-store')
        assert '"add"' in get(port, '/eel.js')[2]
        assert get(port, '/eel')[0] == 400
        assert get(port, '/../main.py')[0] in (403, 404)
        assert Page(port).call('add', 1, 2)['value'] == 3


def test_functions_from_javascript_cannot_replace_eel(tmp_path):
    with app(tmp_path, ADD, {'a.js': 'eel.expose(sleep); eel.expose(print); eel.expose(fine);'},
             after='') as (port, proc):
        assert Page(port).call('add', 1, 2)['value'] == 3
        assert 'function "sleep" has the same name' in output(proc)

def test_starting_does_not_wait_for_the_name_of_the_computer(tmp_path):
    code = 'import socket\ndef slow(name=""):\n    raise SystemExit("asked the network for a name")\nsocket.getfqdn = slow\nimport gevent.socket\ngevent.socket.getfqdn = slow\n' + ADD
    with app(tmp_path, code) as (port, _):
        assert Page(port).call('add', 1, 2)['value'] == 3
