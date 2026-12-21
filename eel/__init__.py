from __future__ import annotations
import traceback
import weakref
from pathlib import Path
from typing import Union, Any, Dict, Iterator, List, Literal, Set, Tuple, Optional, Callable
from urllib.parse import urlsplit
from eel.types import OptionsDictT, WebSocketT
import gevent as gvt
import gevent.event
import gevent.lock
import gevent.pywsgi
from geventwebsocket.exceptions import WebSocketError
from geventwebsocket.handler import WebSocketHandler
import json as jsn
import bottle as btl
import re as rgx
import os
import eel.browsers as brw
import random as rnd
import sys
import mimetypes


# The Windows registry can hold wrong types for these, and then browsers refuse to run the files
for _extension, _type in {'.js': 'application/javascript', '.mjs': 'application/javascript', '.css': 'text/css',
                          '.html': 'text/html', '.svg': 'image/svg+xml', '.wasm': 'application/wasm'}.items():
    mimetypes.add_type(_type, _extension)

_eel_js: str = Path(__file__).with_name('eel.js').read_text(encoding='utf-8')


class _Result:
    '''The answer of a JavaScript function, which may still be on its way.'''

    def __init__(self) -> None:
        self.ready = gvt.event.Event()
        self.ok = True
        self.value: Any = None
        self.stack: Any = None


_websockets: List[Tuple[Any, WebSocketT]] = []
_send_locks: Dict[int, gvt.lock.BoundedSemaphore] = {}
_call_return_values: Dict[float, _Result] = {}
_call_return_callbacks: Dict[float, Tuple[Callable[..., Any], Optional[Callable[..., Any]]]] = {}
_call_number: int = 0
_exposed_functions: Dict[Any, Any] = {}
_js_functions: List[Any] = []
_js_api: Dict[str, Callable[..., Any]] = {}    # What eel.some_js_function refers to, see __getattr__()
_mock_queue: List[Any] = []
_mock_queue_done: Set[Any] = set()
_shutdown: Optional[gvt.Greenlet] = None    # Later assigned as global by _websocket_close()
_server: Optional[gvt.pywsgi.WSGIServer] = None    # Later assigned as global by start()
_stopping: bool = False
root_path: str                              # Later assigned as global by init()

# The maximum time (in milliseconds) that Python will try to retrieve a return value for functions executing in JS
# Can be overridden through `eel.init` with the kwarg `js_result_timeout` (default: 10000)
_js_result_timeout: int = 10000

# Attribute holding the start args from calls to eel.start()
_start_args: OptionsDictT = {}

# == Temporary (suppressible) error message to inform users of breaking API change for v1.0.0 ===
api_error_message: str = '''
----------------------------------------------------------------------------------
  'options' argument deprecated in v1.0.0, see https://github.com/ChrisKnott/Eel
  To suppress this error, add 'suppress_error=True' to start() call.
  This option will be removed in future versions
----------------------------------------------------------------------------------
'''
# ===============================================================================================


# Public functions


def expose(name_or_function: Optional[Callable[..., Any]] = None) -> Callable[..., Any]:
    '''Decorator to expose Python callables via Eel's JavaScript API.

    When an exposed function is called, a callback function can be passed
    immediately afterwards. This callback will be called asynchronously with
    the return value (possibly `None`) when the Python function has finished
    executing.

    Blocking calls to the exposed function from the JavaScript side are only
    possible using the :code:`await` keyword inside an :code:`async function`.
    These still have to make a call to the response, i.e.
    :code:`await eel.py_random()();` inside an :code:`async function` will work,
    but just :code:`await eel.py_random();` will not.

    :Example:

    In Python do:

    .. code-block:: python

        @expose
        def say_hello_py(name: str = 'You') -> None:
            print(f'{name} said hello from the JavaScript world!')

    In JavaScript do:

    .. code-block:: javascript

        eel.say_hello_py('Alice')();

    Expected output on the Python console::

        Alice said hello from the JavaScript world!

    '''
    # Deal with '@eel.expose()' - treat as '@eel.expose'
    if name_or_function is None:
        return expose

    if isinstance(name_or_function, str):   # Called as '@eel.expose("my_name")'
        name = name_or_function

        def decorator(function: Callable[..., Any]) -> Any:
            _expose(name, function)
            return function
        return decorator
    else:
        function = name_or_function
        _expose(function.__name__, function)
        return function


def _split_arguments(code: str, start: int) -> Optional[List[str]]:
    '''The arguments of a JavaScript call whose opening bracket is right before `start`, or `None` if it never ends.'''
    out: List[str] = []
    depth = 0
    begin = i = start
    while i < len(code):
        c = code[i]
        if c in '"\'`':
            i += 1
            while i < len(code) and code[i] != c:
                i += 2 if code[i] == '\\' else 1
        elif code.startswith('//', i):
            i = code.find('\n', i)
            if i < 0:
                return None
        elif code.startswith('/*', i):
            i = code.find('*/', i) + 1
            if i <= 0:
                return None
        elif c in '([{':
            depth += 1
        elif c in ')]}':
            if depth == 0:
                return out + [code[begin:i]]
            depth -= 1
        elif c == ',' and depth == 0:
            out.append(code[begin:i])
            begin = i + 1
        i += 1
    return None


def _find_exposed_js_functions(code: str) -> Iterator[str]:
    '''Names given to `eel.expose()` in JavaScript code.

    Examples: `eel.expose(w, "func_name")`, `eel.expose(func_name)`, `eel.expose((function (e){}), "func_name")`
    '''
    for match in rgx.finditer(r'\beel\.expose\(', code):
        arguments = _split_arguments(code, match.end())
        if arguments is None:
            # Quotes inside a regular expression can confuse the reader; the name is still easy to find
            simple = rgx.compile(r',\s*["\']([^"\']+)["\']\s*\)').search(code, match.end())
            name = simple[1] if simple else ''
        else:
            arguments = [rgx.sub(r'/\*.*?\*/', '', a, flags=rgx.S).strip() for a in arguments]
            arguments = [a for a in arguments if a]
            name = arguments[min(1, len(arguments) - 1)] if arguments else ''
            named = rgx.match(r'\(*\s*(?:async\s+)?function\s*\*?\s*(\w+)\s*\(', name)
            name = named[1] if named else name.strip('"\'` \t\r\n')
        if name.isidentifier():
            yield name


def init(
        path: str,
        allowed_extensions: List[str] = ['.js', '.html', '.txt', '.htm', '.xhtml', '.vue'],
        js_result_timeout: int = 10000) -> None:
    '''Initialise Eel.

    This function should be called before :func:`start()` to initialise the
    parameters for the web interface, such as the path to the files to be
    served.

    :param path: Sets the path on the filesystem where files to be served to
        the browser are located, e.g. :file:`web`.
    :param allowed_extensions: A list of filename extensions which will be
        parsed for exposed eel functions which should be callable from python.
        Files with extensions not in *allowed_extensions* will still be served,
        but any JavaScript functions, even if marked as exposed, will not be
        accessible from python.
        *Default:* :code:`['.js', '.html', '.txt', '.htm', '.xhtml', '.vue']`.
    :param js_result_timeout: How long Eel should be waiting to register the
        results from a call to Eel's JavaScript API before before timing out.
        *Default:* :code:`10000` milliseconds.
    '''
    global root_path, _js_functions, _js_result_timeout
    root_path = _get_real_path(path)

    js_functions: Set[str] = set()
    for root, folders, files in os.walk(root_path):
        # Installed packages are not part of the app, and there can be thousands of files
        folders[:] = [f for f in folders if f != 'node_modules']
        for name in files:
            if not any(name.endswith(ext) for ext in allowed_extensions):
                continue

            try:
                with open(os.path.join(root, name), encoding='utf-8') as file:
                    js_functions.update(_find_exposed_js_functions(file.read()))
            except UnicodeDecodeError:
                pass    # Malformed file probably

    for reserved in sorted(js_functions & _RESERVED):
        print(f'Eel: the JavaScript function "{reserved}" has the same name as eel.{reserved}() in Python and '
              f'cannot be called. Expose it with another name: eel.expose({reserved}, "my_{reserved}")', file=sys.stderr)
    js_functions -= _RESERVED

    _js_functions = list(js_functions)
    for js_function in _js_functions:
        _mock_js_function(js_function)

    _js_result_timeout = js_result_timeout


def start(
        *start_urls: str,
        mode: Optional[Union[str, Literal[False]]] = 'chrome',
        host: str = 'localhost',
        port: int = 8000,
        block: bool = True,
        jinja_templates: Optional[str] = None,
        cmdline_args: List[str] = ['--disable-http-cache'],
        size: Optional[Tuple[int, int]] = None,
        position: Optional[Tuple[int, int]] = None,
        geometry: Dict[str, Tuple[int, int]] = {},
        close_callback: Optional[Callable[..., Any]] = None,
        app_mode: bool = True,
        all_interfaces: bool = False,
        disable_cache: bool = True,
        default_path: str = 'index.html',
        app: btl.Bottle = btl.default_app(),
        shutdown_delay: float = 1.0,
        suppress_error: bool = False,
        allowed_origins: Optional[List[str]] = None,
        jinja_globals: Optional[Dict[str, Any]] = None) -> None:
    '''Start the Eel app.

    Suppose you put all the frontend files in a directory called
    :file:`web`, including your start page :file:`main.html`, then the app
    is started like this:

    .. code-block:: python

        import eel
        eel.init('web')
        eel.start('main.html')

    This will start a webserver on the default settings
    (http://localhost:8000) and open a browser to
    http://localhost:8000/main.html.

    If Chrome or Chromium is installed then by default it will open that in
    *App Mode* (with the `--app` cmdline flag), regardless of what the OS's
    default browser is set to (it is possible to override this behaviour).

    :param mode: What browser is used, e.g. :code:`'chrome'`,
        :code:`'electron'`, :code:`'edge'`, :code:`'custom'`. Can also be
        `None` or `False` to not open a window. *Default:* :code:`'chrome'`.
    :param host: Hostname used for Bottle server. *Default:*
        :code:`'localhost'`.
    :param port: Port used for Bottle server. Use :code:`0` for port to be
        picked automatically. *Default:* :code:`8000`.
    :param block: Whether the call to :func:`start()` blocks the calling
        thread. *Default:* `True`.
    :param jinja_templates: Folder for :mod:`jinja2` templates, e.g.
        :file:`my_templates`. *Default:* `None`.
    :param cmdline_args: A list of strings to pass to the command starting the
        browser. For example, we might add extra flags to Chrome with
        :code:`eel.start('main.html', mode='chrome-app', port=8080,
        cmdline_args=['--start-fullscreen', '--browser-startup-dialog'])`.
        *Default:* :code:`[]`.
    :param size: Tuple specifying the (width, height) of the main window in
        pixels. *Default:* `None`.
    :param position: Tuple specifying the (left, top) position of the main
        window in pixels. *Default*: `None`.
    :param geometry: A dictionary of specifying the size/position for all
        windows. The keys should be the relative path of the page, and the
        values should be a dictionary of the form
        :code:`{'size': (200, 100), 'position': (300, 50)}`. *Default:*
        :code:`{}`.
    :param close_callback: A lambda or function that is called when a websocket
        or window closes (i.e. when the user closes the window). It should take
        two arguments: a string which is the relative path of the page that
        just closed, and a list of the other websockets that are still open.
        *Default:* `None`.
    :param app_mode: Whether to run Chrome/Edge in App Mode. You can also
        specify *mode* as :code:`mode='chrome-app'` as a shorthand to start
        Chrome in App Mode.
    :param all_interfaces: Whether to allow the :mod:`bottle` server to listen
        for connections on all interfaces.
    :param disable_cache: Sets the no-store response header when serving
        assets.
    :param default_path: The default file to retrieve for the root URL.
    :param app: An instance of :class:`bottle.Bottle` which will be used rather
        than creating a fresh one. This can be used to install middleware on
        the instance before starting Eel, e.g. for session management,
        authentication, etc. If *app* is not a :class:`bottle.Bottle` instance,
        you will need to call :code:`eel.register_eel_routes(app)` on your
        custom app instance.
    :param shutdown_delay: Timer configurable for Eel's shutdown detection
        mechanism, whereby when any websocket closes, it waits *shutdown_delay*
        seconds, and then checks if there are now any websocket connections.
        If not, then Eel closes. In case the user has closed the browser and
        wants to exit the program. *Default:* :code:`1.0` seconds.
    :param suppress_error: Temporary (suppressible) error message to inform
        users of breaking API change for v1.0.0. Set to `True` to suppress
        the error message.
    :param allowed_origins: Websites which may call the exposed Python
        functions, e.g. :code:`['https://my-app.example']`. Pages served by Eel
        and pages from `localhost` (such as a development server) always can.
        Use :code:`['*']` to allow every website, which is dangerous.
        *Default:* `None`.
    :param jinja_globals: Variables and functions which are available in all
        :mod:`jinja2` templates. *Default:* `None`.
    '''
    _start_args.update({
        'mode': mode,
        'host': host,
        'port': port,
        'block': block,
        'jinja_templates': jinja_templates,
        'cmdline_args': cmdline_args,
        'size': size,
        'position': position,
        'geometry': geometry,
        'close_callback': close_callback,
        'app_mode': app_mode,
        'all_interfaces': all_interfaces,
        'disable_cache': disable_cache,
        'default_path': default_path,
        'app': app,
        'shutdown_delay': shutdown_delay,
        'suppress_error': suppress_error,
        'allowed_origins': allowed_origins or [],
        'jinja_globals': jinja_globals or {},
    })

    if _start_args['jinja_templates'] is not None:
        from jinja2 import Environment, FileSystemLoader, select_autoescape
        if not isinstance(_start_args['jinja_templates'], str):
            raise TypeError("'jinja_templates' start_arg/option must be of type str")
        templates_path = os.path.join(root_path, _start_args['jinja_templates'])
        _start_args['jinja_env'] = Environment(
            loader=FileSystemLoader(templates_path),
            autoescape=select_autoescape(['html', 'xml'])
        )
        _start_args['jinja_env'].globals.update(_start_args['jinja_globals'])

    # verify shutdown_delay is correct value
    if not isinstance(_start_args['shutdown_delay'], (int, float)):
        raise ValueError(
            '`shutdown_delay` must be a number, '
            'got a {}'.format(type(_start_args['shutdown_delay']))
        )

    if _start_args['all_interfaces'] is True:
        HOST = '0.0.0.0'
    else:
        if not isinstance(_start_args['host'], str):
            raise TypeError("'host' start_arg/option must be of type str")
        HOST = _start_args['host']

    app = _start_args['app']
    register_eel_routes(app if isinstance(app, btl.Bottle) else btl.default_app())

    # Start the webserver before the browser: the page can load at once, and a port which is already in use is
    # reported here instead of showing a window of another app
    global _server, _stopping
    _stopping = False
    # Without SERVER_NAME, gevent asks the network for the name of this computer, which can take many seconds on macOS
    server = _server = gvt.pywsgi.WSGIServer((HOST, int(_start_args['port'])), app, handler_class=WebSocketHandler,
                                             environ={'SERVER_NAME': HOST})
    server.start()
    _start_args['port'] = server.server_port    # Was 0 if the port is picked automatically

    # Launch the browser to the starting URLs
    try:
        show(*start_urls)
    except BaseException:
        server.stop()
        raise

    if _start_args['block']:
        server.serve_forever()    # Until eel.stop() is called


def stop(close_windows: bool = True) -> None:
    '''Stop the Eel app.

    The webserver is stopped, and :func:`eel.start()` returns if it was
    blocking. It can be called from an exposed function, for example by a
    "Quit" button.

    :param close_windows: Whether to close the windows of the app as well.
        Browsers only allow this for windows in App Mode. *Default:* `True`.
    '''
    global _stopping
    if _server is None or _stopping:
        return
    _stopping = True
    if close_windows:
        for _, ws in list(_websockets):
            _repeated_send(ws, _safe_json({'stop': True}))
    # Leave a moment to send the messages, and the return value of the function which called us
    gvt.spawn_later(0.1, _server.stop, timeout=1)


def show(*start_urls: str) -> None:
    '''Show the specified URL(s) in the browser.

    Suppose you have two files in your :file:`web` folder. The file
    :file:`hello.html` regularly includes :file:`eel.js` and provides
    interactivity, and the file :file:`goodbye.html` does not include
    :file:`eel.js` and simply provides plain HTML content not reliant on Eel.

    First, we defien a callback function to be called when the browser
    window is closed:

    .. code-block:: python

        def last_calls():
           eel.show('goodbye.html')

    Now we initialise and start Eel, with a :code:`close_callback` to our
    function:

    ..code-block:: python

        eel.init('web')
        eel.start('hello.html', mode='chrome-app', close_callback=last_calls)

    When the websocket from :file:`hello.html` is closed (e.g. because the
    user closed the browser window), Eel will wait *shutdown_delay* seconds
    (by default 1 second), then call our :code:`last_calls()` function, which
    opens another window with the :file:`goodbye.html` shown before our Eel app
    terminates.

    :param start_urls: One or more URLs to be opened.
    '''
    brw.open(list(start_urls), _start_args)


def sleep(seconds: Union[int, float]) -> None:
    '''A non-blocking sleep call compatible with the Gevent event loop.

    .. note::
        While this function simply wraps :func:`gevent.sleep()`, it is better
        to call :func:`eel.sleep()` in your eel app, as this will ensure future
        compatibility in case the implementation of Eel should change in some
        respect.

    :param seconds: The number of seconds to sleep.
    '''
    gvt.sleep(seconds)


def spawn(function: Callable[..., Any], *args: Any, **kwargs: Any) -> gvt.Greenlet:
    '''Spawn a new Greenlet.

    Calling this function will spawn a new :class:`gevent.Greenlet` running
    *function* asynchronously.

    .. caution::
        If you spawn your own Greenlets to run in addition to those spawned by
        Eel's internal core functionality, you will have to ensure that those
        Greenlets will terminate as appropriate (either by returning or by
        being killed via Gevent's kill mechanism), otherwise your app may not
        terminate correctly when Eel itself terminates.

    :param function: The function to be called and run as the Greenlet.
    :param *args: Any positional arguments that should be passed to *function*.
    :param **kwargs: Any key-word arguments that should be passed to
        *function*.
    '''
    return gvt.spawn(function, *args, **kwargs)


# Bottle Routes


def _eel() -> str:
    start_geometry = {'default': {'size': _start_args['size'],
                                  'position': _start_args['position']},
                      'pages':   _start_args['geometry']}

    page = _eel_js.replace('/** _py_functions **/',
                           '_py_functions: %s,' % _safe_json(list(_exposed_functions.keys())))
    page = page.replace('/** _start_geometry **/',
                        '_start_geometry: %s,' % _safe_json(start_geometry))
    btl.response.content_type = 'application/javascript'
    _set_response_headers(btl.response)
    return page


def _root() -> btl.Response:
    if not isinstance(_start_args['default_path'], str):
        raise TypeError("'default_path' start_arg/option must be of type str")
    return _static(_start_args['default_path'])


def _static(path: str) -> btl.Response:
    response = None
    if 'jinja_env' in _start_args and 'jinja_templates' in _start_args:
        if not isinstance(_start_args['jinja_templates'], str):
            raise TypeError("'jinja_templates' start_arg/option must be of type str")
        template_prefix = _start_args['jinja_templates'] + '/'
        if path.startswith(template_prefix):
            n = len(template_prefix)
            template = _start_args['jinja_env'].get_template(path[n:])
            response = btl.HTTPResponse(template.render())

    if response is None:
        response = btl.static_file(path, root=root_path)

    _set_response_headers(response)
    return response


def _is_allowed_origin(origin: Optional[str], host: str) -> bool:
    '''Whether a page may call Python.

    Browsers let every website connect to servers on this computer, and leave it to the server to refuse. Without this
    check, any website the user visits while the app is running could call the exposed functions.
    '''
    allowed = _start_args.get('allowed_origins') or []
    if not origin or '*' in allowed or origin.rstrip('/') in [a.rstrip('/') for a in allowed]:
        return True    # Browsers always send the origin; other programs do not have to
    try:
        parts = urlsplit(origin)
        name = parts.hostname
    except ValueError:
        return False
    if name in ('localhost', '127.0.0.1', '::1'):
        return True
    own = _start_args.get('host')
    if _start_args.get('all_interfaces') or own in ('0.0.0.0', '::', ''):
        return parts.netloc.lower() == host.lower()
    # `host` in the request is not enough here: a website can point its own name to this computer (DNS rebinding)
    return name is not None and name == own


def _websocket() -> Any:
    ws: Optional[WebSocketT] = btl.request.environ.get('wsgi.websocket')
    if ws is None:
        return btl.HTTPResponse('This address is only for the connection of eel.js', status=400)

    origin = btl.request.environ.get('HTTP_ORIGIN')
    if not _is_allowed_origin(origin, btl.request.environ.get('HTTP_HOST', '')):
        print(f'Eel refused a connection from the website {origin!r}. If this is your own page, '
              f'use eel.start(..., allowed_origins=[{origin!r}])', file=sys.stderr)
        # Written by hand, because ws.close() of gevent-websocket sends a wrong code. 1008 tells eel.js to give up.
        reason = (1008).to_bytes(2, 'big') + b'origin not allowed'
        try:
            ws.raw_write(bytes([0x88, len(reason)]) + reason)
            ws.raw_write = lambda _data: None    # It would send a second one, which browsers treat as an error
            # Throw away what the website sends until it has seen this, or the message would get lost
            with gvt.Timeout(2, False):
                while ws.receive() is not None:
                    pass
        except (WebSocketError, OSError):
            pass
        return None

    for js_function in _js_functions:
        _import_js_function(js_function)

    _send_locks[id(ws)] = gvt.lock.BoundedSemaphore()
    page = btl.request.query.page
    connection = (page, ws)
    try:
        if page not in _mock_queue_done:
            _mock_queue_done.add(page)
            for call in list(_mock_queue):
                _repeated_send(ws, _safe_json(call))

        _websockets.append(connection)

        while True:
            try:
                msg = ws.receive()
            except (WebSocketError, OSError):
                break    # The connection broke without being closed
            if msg is None:
                break
            try:
                message = jsn.loads(msg)
            except ValueError:
                print('Invalid message received: ', msg, file=sys.stderr)
                continue
            spawn(_process_message, message, ws)
    finally:
        if connection in _websockets:
            _websockets.remove(connection)
        _send_locks.pop(id(ws), None)

    if not _stopping:
        _websocket_close(page)
    return None


BOTTLE_ROUTES: Dict[str, Tuple[Callable[..., Any], Dict[Any, Any]]] = {
    "/eel.js": (_eel, dict()),
    "/": (_root, dict()),
    "/<path:path>": (_static, dict()),
    "/eel": (_websocket, dict())
}


def register_eel_routes(app: btl.Bottle) -> None:
    '''Register the required eel routes with `app`.

    .. note::

        :func:`eel.register_eel_routes()` is normally invoked implicitly by
        :func:`eel.start()` and does not need to be called explicitly in most
        cases. Registering the eel routes explicitly is only needed if you are
        passing something other than an instance of :class:`bottle.Bottle` to
        :func:`eel.start()`.

    :Example:

        >>> app = bottle.Bottle()
        >>> eel.register_eel_routes(app)
        >>> middleware = beaker.middleware.SessionMiddleware(app)
        >>> eel.start(app=middleware)

    '''
    for route_path, route_params in BOTTLE_ROUTES.items():
        route_func, route_kwargs = route_params
        app.route(path=route_path, callback=route_func, **route_kwargs)


# Private functions


def _safe_json(obj: Any) -> str:
    return jsn.dumps(obj, default=lambda o: None)


def _repeated_send(ws: WebSocketT, msg: str) -> None:
    # Large messages are sent in pieces. Only one greenlet may send at a time, or the pieces of two messages mix.
    lock = _send_locks.get(id(ws))
    if lock is None:
        return    # Already closed
    with lock:
        try:
            ws.send(msg)
        except (WebSocketError, OSError):
            pass    # The window is gone; the loop in _websocket() deals with it


def _process_message(message: Dict[str, Any], ws: WebSocketT) -> None:
    if 'call' in message:
        error_info = {}
        try:
            return_val = _exposed_functions[message['name']](*message['args'])
            status = 'ok'
        except Exception as e:
            err_traceback = traceback.format_exc()
            traceback.print_exc()
            return_val = None
            status = 'error'
            error_info['errorText'] = repr(e)
            error_info['errorTraceback'] = err_traceback
        _repeated_send(ws, _safe_json({ 'return': message['call'],
                                        'status': status,
                                        'value': return_val,
                                        'error': error_info,}))
    elif 'return' in message:
        call_id = message['return']
        ok = message.get('status', 'ok') == 'ok'
        if call_id in _call_return_callbacks:
            callbacks = _call_return_callbacks.pop(call_id)
            _give_result(callbacks, ok, message.get('value') if ok else message.get('error'), message.get('stack'))
        elif call_id in _call_return_values:
            result = _call_return_values.pop(call_id)
            result.ok = ok
            result.value = message.get('value') if ok else message.get('error')
            result.stack = message.get('stack')
            result.ready.set()

    else:
        print('Invalid message received: ', message)


def _give_result(callbacks: Tuple[Callable[..., Any], Optional[Callable[..., Any]]], ok: bool, value: Any, stack: Any) -> None:
    callback, error_callback = callbacks
    if ok:
        callback(value)
    elif error_callback is not None:
        error_callback(value, stack)
    else:
        _print_js_error(value, stack)


def _print_js_error(error: Any, stack: Any) -> None:
    print(f'Error in a JavaScript function called from Python: {error}\n{stack or ""}', file=sys.stderr)


def _get_real_path(path: str) -> str:
    if getattr(sys, 'frozen', False):
        # PyInstaller sets _MEIPASS; cx_Freeze puts the files next to the program
        return os.path.join(getattr(sys, '_MEIPASS', os.path.dirname(sys.executable)), path)
    else:
        return os.path.abspath(path)


def _mock_js_function(f: str) -> None:
    _js_api[f] = lambda *args: _mock_call(f, args)


def _import_js_function(f: str) -> None:
    _js_api[f] = lambda *args: _js_call(f, args)


def _call_object(name: str, args: Any) -> Dict[str, Any]:
    global _call_number
    _call_number += 1
    call_id = _call_number + rnd.random()
    return {'call': call_id, 'name': name, 'args': args}


def _mock_call(name: str, args: Any) -> Callable[[Optional[Callable[..., Any]], Optional[Callable[..., Any]]], Any]:
    call_object = _call_object(name, args)
    global _mock_queue
    _mock_queue += [call_object]
    return _call_return(call_object)


def _js_call(name: str, args: Any) -> Callable[[Optional[Callable[..., Any]], Optional[Callable[..., Any]]], Any]:
    call_object = _call_object(name, args)
    return_func = _call_return(call_object)    # Before sending: the answer can arrive while we still send
    msg = _safe_json(call_object)
    for _, ws in list(_websockets):
        _repeated_send(ws, msg)
    return return_func


def _call_return(call: Dict[str, Any]) -> Callable[[Optional[Callable[..., Any]], Optional[Callable[..., Any]]], Any]:
    call_id = call['call']
    result = _call_return_values[call_id] = _Result()

    def return_func(callback: Optional[Callable[..., Any]] = None,
                    error_callback: Optional[Callable[..., Any]] = None) -> Any:
        if callback is not None:
            if result.ready.is_set():
                spawn(_give_result, (callback, error_callback), result.ok, result.value, result.stack)
            else:
                _call_return_callbacks[call_id] = (callback, error_callback)
            return None
        if not result.ready.wait(_js_result_timeout / 1000):
            return None
        if not result.ok:
            _print_js_error(result.value, result.stack)
            return None
        return result.value

    # Nobody can ask for the result any more when the function above is gone, so do not keep it
    weakref.finalize(return_func, _call_return_values.pop, call_id, None).atexit = False
    return return_func


def _expose(name: str, function: Callable[..., Any]) -> None:
    msg = 'Already exposed function with name "%s"' % name
    assert name not in _exposed_functions, msg
    _exposed_functions[name] = function


def _detect_shutdown() -> None:
    if len(_websockets) == 0:
        sys.exit()


def _websocket_close(page: str) -> None:
    global _shutdown

    close_callback = _start_args.get('close_callback')

    if close_callback is not None:
        if not callable(close_callback):
            raise TypeError("'close_callback' start_arg/option must be callable or None")
        sockets = [p for _, p in _websockets]
        close_callback(page, sockets)
    else:
        if isinstance(_shutdown, gvt.Greenlet):
            _shutdown.kill()

        _shutdown = gvt.spawn_later(_start_args['shutdown_delay'], _detect_shutdown)


def _set_response_headers(response: btl.Response) -> None:
    if _start_args['disable_cache']:
        # https://stackoverflow.com/a/24748094/280852
        response.set_header('Cache-Control', 'no-store')


# Names which functions from JavaScript may not replace
_RESERVED: Set[str] = set(globals())


def __getattr__(name: str) -> Any:
    if name in _js_api:
        return _js_api[name]
    raise AttributeError(f"module 'eel' has no attribute '{name}'. If it is a JavaScript function, expose it with "
                         f"eel.expose({name}) in a file inside the folder given to eel.init()")
