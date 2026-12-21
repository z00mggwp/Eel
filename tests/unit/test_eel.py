import eel
import pytest
from pathlib import Path

# Directory for testing eel.__init__
INIT_DIR = Path(__file__).parents[1] / 'data' / 'init_test'


@pytest.mark.parametrize('js_code, expected_matches', [
    ('eel.expose(w,"say_hello_js")', ['say_hello_js']),
    ('eel.expose(function(e){console.log(e)},"show_log_alt")', ['show_log_alt']),
    (' \t\nwindow.eel.expose((function show_log(e) {console.log(e)}), "show_log")\n', ['show_log']),
    ((INIT_DIR / 'minified.js').read_text(), ['say_hello_js', 'show_log_alt', 'show_log']),
    ((INIT_DIR / 'sample.html').read_text(), ['say_hello_js']),
    ((INIT_DIR / 'App.tsx').read_text(), ['say_hello_js', 'show_log']),
    ((INIT_DIR / 'hello.html').read_text(), ['say_hello_js', 'js_random']),
    ('eel.expose(async function load(a, b) { return [a, b]; });', ['load']),
    ('eel.expose((a, b) => a + ")" + b, `pick`)', ['pick']),
    ('eel.expose(s => s.replace(/"/g, ""), "unquote")', ['unquote']),
    ('eel.expose(f, /* the name */ "named")', ['named']),
    ('eel.expose(f, "not a name"); eel.expose(; myeel.expose(g)', []),
])
def test_exposed_js_functions(js_code, expected_matches):
    """Test the search for exposed functions against several specific test cases."""
    matches = list(eel._find_exposed_js_functions(js_code))
    assert matches == expected_matches, f'Expected {expected_matches} (found: {matches}) in: {js_code}'


def test_init():
    """Test eel.init() against a test directory and ensure that all JS functions are in the global _js_functions."""
    eel.init(path=INIT_DIR)
    result = sorted(eel._js_functions)
    functions = ['js_random', 'say_hello_js', 'show_log', 'show_log_alt']
    assert result == functions, f'Expected {functions} (found: {result}) in {INIT_DIR}'
