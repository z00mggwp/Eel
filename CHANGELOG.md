# Change log

### 0.19.0

First release of the maintained fork.

**Security**

* Connections from other websites are refused. Before, any website that the user visited while an Eel app was running could call its exposed Python functions. Pages from `localhost` are still accepted, so development servers keep working. Use `allowed_origins` for pages hosted elsewhere.
* Names found in JavaScript files are no longer run as Python code with `exec()`.

**Fixed**

* Messages which are sent at the same time no longer mix (`Invalid frame header`, upstream #536).
* The app ends when a connection breaks without being closed (upstream #610, #318).
* Apps without a console no longer crash when they open Edge or Electron (upstream #654, #626). The output of the browser is no longer sent to a pipe that nobody reads, which could freeze it.
* Results and callbacks are no longer kept in memory forever, in Python and in JavaScript (upstream #542).
* An error in a JavaScript function called without a callback is printed at once. Before, Python waited for the whole timeout.
* `js_result_timeout` is exact. It could take many times longer on Windows.
* A callback given after the result has arrived is called.
* Apps no longer wait for many seconds when starting on macOS, where the server asked the network for the name of the computer.
* The server starts before the browser. If the port is in use, `eel.start()` raises an error without opening a window.
* JavaScript functions named like a function of Eel, such as `sleep`, no longer break Eel. A message explains how to rename them.
* `eel.expose()` in JavaScript works with async functions without a name argument.
* `python -m eel` works with new versions of setuptools, which no longer have `pkg_resources`.

**Added**

* `eel.stop()` (upstream #564).
* The page connects to Python again after a lost connection (idea from upstream #687). Calls made in the meantime are sent later.
* Exposed JavaScript functions can be `async`; Python receives the value.
* Edge is used when Chrome is not found. Edge also works on macOS and Linux (upstream #681). Browsers installed with Flatpak are found (upstream #534).
* `jinja_globals` (upstream #217, #504, #756).
* A PyInstaller hook, so that `eel.js` is included without options (upstream #175). cx_Freeze is supported (upstream #465).
* Electron is also found in the `node_modules` folder of the project.

**Changed**

* Python 3.10 or newer is needed.
* `bottle-websocket`, `future`, `pyparsing`, `typing_extensions` and `importlib_resources` are no longer needed. `eel.EXPOSED_JS_FUNCTIONS` is gone.
* `node_modules` folders are not searched for exposed functions.
* `eel.start(..., port=0)` with a taken port, or a missing browser, stops the server again before raising the error.

### 0.18.2

* Switch from using `pkg_resources` to `importlib.resources`: https://github.com/python-eel/Eel/pull/766

### 0.18.1

* Fix: Include `typing_extensions` in install requirements.

### 0.18.0
* Added support for MS Internet Explorer in #744.
* Added supported for app_mode in the Edge browser in #744.
* Improved type annotations in #683.

### 0.17.0
* Adds support for Python 3.11 and Python 3.12

### v0.16.0
* Drop support for Python versions below 3.7

### v0.15.3
* Comprehensive type hints implement by @thatfloflo in https://github.com/python-eel/Eel/pull/577.

### v0.15.2
* Adds `register_eel_routes` to handle applying Eel routes to non-Bottle custom app instances.

### v0.15.1
* Bump bottle dependency from 0.12.13 to 0.12.20 to address the critical CVE-2022-31799 and moderate CVE-2020-28473.

### v0.15.0
* Add `shutdown_delay` as a `start()` function parameter ([#529](https://github.com/python-eel/Eel/pull/529))

### v0.14.0
* Change JS function name parsing to use PyParsing rather than regex, courtesy @KyleKing.

### v0.13.2
* Add `default_path` start arg to define a default file to retrieve when hitting the root URL.

### v0.13.1
* Shut down the Eel server less aggressively when websockets get closed (#337)

## v0.13.0
* Drop support for Python versions below 3.6
* Add `jinja2` as an extra for pip installation, e.g. `pip install eel[jinja2]`.
* Bump dependencies in examples to dismiss github security notices. We probably want to set up a policy to ignore example dependencies as they shouldn't be considered a source of vulnerabilities.
* Disable edge on non-Windows platforms until we implement proper support.

### v0.12.4
* Return greenlet task from `spawn()` ([#300](https://github.com/samuelhwilliams/Eel/pull/300))
* Set JS mimetype to reduce errors on Windows platform ([#289](https://github.com/samuelhwilliams/Eel/pull/289))

### v0.12.3
* Search for Chromium on macOS.

### v0.12.2
* Fix a bug that prevents using middleware via a custom Bottle.

### v0.12.1
* Check that Chrome path is a file that exists on Windows before blindly returning it.

## v0.12.0
* Allow users to override the amount of time Python will wait for Javascript functions running via Eel to run before bailing and returning None.

### v0.11.1
* Fix the implementation of #203, allowing users to pass their own bottle instances into Eel.

## v0.11.0
* Added support for `app` parameter to `eel.start`, which will override the bottle app instance used to run eel. This
allows developers to apply any middleware they wish to before handing over to eel.
* Disable page caching by default via new `disable_cache` parameter to `eel.start`.
* Add support for listening on all network interfaces via new `all_interfaces` parameter to `eel.start`.
* Support for Microsoft Edge

### v0.10.4
* Fix PyPi project description.

### v0.10.3
* Fix a bug that prevented using Eel without Jinja templating.

### v0.10.2
* Only render templates from within the declared jinja template directory.

### v0.10.1
* Avoid name collisions when using Electron, so jQuery etc work normally

## v0.10.0
* Corrective version bump after new feature included in 0.9.13
* Fix a bug with example 06 for Jinja templating; the `templates` kwarg to `eel.start` takes a filepath, not a bool.

### v0.9.13
* Add support for Jinja templating.

### Earlier
* No changelog notes for earlier versions.
