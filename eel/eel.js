window.eel = {
    _host: window.location.origin,

    set_host: function (hostname) {
        eel._host = hostname
    },

    expose: function(f, name) {
        if(name === undefined){
            name = f.name;
        }

        eel._exposed_functions[name] = f;
    },

    guid: function() {
        return eel._guid;
    },

    // These get dynamically added by library when file is served
    /** _py_functions **/
    /** _start_geometry **/

    _guid: ([1e7]+-1e3+-4e3+-8e3+-1e11).replace(/[018]/g, c =>
            (c ^ crypto.getRandomValues(new Uint8Array(1))[0] & 15 >> c / 4).toString(16)
        ),

    _exposed_functions: {},

    _mock_queue: [],

    _import_py_function: function(name) {
        eel[name] = function() {
            let call_object = eel._call_object(name, arguments);
            eel._send(call_object);
            return eel._call_return(call_object);
        }
    },

    // Sends a message, or keeps it until there is a connection
    _send: function(message) {
        if(eel._websocket && eel._websocket.readyState === WebSocket.OPEN) {
            eel._websocket.send(eel._toJSON(message));
        } else {
            eel._mock_queue.push(message);
        }
    },

    _call_number: 0,

    _call_return_callbacks: {},

    _call_object: function(name, args) {
        let arg_array = [];
        for(let i = 0; i < args.length; i++){
            arg_array.push(args[i]);
        }

        let call_id = (eel._call_number += 1) + Math.random();
        return {'call': call_id, 'name': name, 'args': arg_array};
    },

    _sleep: function(ms) {
        return new Promise(resolve => setTimeout(resolve, ms));
    },

    _toJSON: function(obj) {
        return JSON.stringify(obj, (k, v) => v === undefined ? null : v);
    },

    _call_return: function(call) {
        return function(callback = null) {
            if(callback != null) {
                eel._call_return_callbacks[call.call] = {resolve: callback};
            } else {
                return new Promise(function(resolve, reject) {
                    eel._call_return_callbacks[call.call] = {resolve: resolve, reject: reject};
                });
            }
        }
    },

    _position_window: function(page) {
        let size = eel._start_geometry['default'].size;
        let position = eel._start_geometry['default'].position;

        if(page in eel._start_geometry.pages) {
            size = eel._start_geometry.pages[page].size;
            position = eel._start_geometry.pages[page].position;
        }

        if(size != null){
            window.resizeTo(size[0], size[1]);
        }

        if(position != null){
            window.moveTo(position[0], position[1]);
        }
    },

    // Sends the result of an exposed function to Python
    _answer: function(call, status, value) {
        let message = {'return': call, 'status': status};
        if(status === 'ok') {
            message.value = value;
        } else {
            message.error = value && value.message !== undefined ? value.message : String(value);
            message.stack = value && value.stack;
        }
        eel._send(message);
    },

    _on_message: function(message) {
        if('call' in message) {
            // Python making a function call into us
            if(message.name in eel._exposed_functions) {
                try {
                    let return_val = eel._exposed_functions[message.name](...message.args);
                    if(return_val && typeof return_val.then === 'function') {
                        // An async function: Python gets the value, not the promise
                        return_val.then(v => eel._answer(message.call, 'ok', v), err => eel._answer(message.call, 'error', err));
                    } else {
                        eel._answer(message.call, 'ok', return_val);
                    }
                } catch(err) {
                    eel._answer(message.call, 'error', err);
                }
            }
        } else if('return' in message) {
            // Python returning a value to us
            let callback = eel._call_return_callbacks[message['return']];
            delete eel._call_return_callbacks[message['return']];
            if(callback && message['status'] === 'ok') {
                callback.resolve(message.value);
            } else if(callback && callback.reject) {
                callback.reject(message['error']);
            }
        } else if('stop' in message) {
            // eel.stop() was called
            eel._stopped = true;
            window.close();
        } else {
            throw 'Invalid message ' + message;
        }
    },

    _stopped: false,

    _attempts: 0,

    _connect: function() {
        let websocket_addr = (eel._host + '/eel').replace('http', 'ws');
        websocket_addr += ('?page=' + window.location.pathname.substring(1));
        let websocket = eel._websocket = new WebSocket(websocket_addr);

        websocket.onopen = function() {
            eel._attempts = 0;
            while(eel._mock_queue.length > 0 && websocket.readyState === WebSocket.OPEN) {
                websocket.send(eel._toJSON(eel._mock_queue.shift()));
            }
        };

        websocket.onmessage = function (e) {
            eel._on_message(JSON.parse(e.data));
        };

        websocket.onclose = function(e) {
            // Answers to calls that were already sent will never come. Calls which are still waiting are sent later.
            let waiting = eel._mock_queue.map(message => String(message.call));
            for(let id of Object.keys(eel._call_return_callbacks)) {
                if(!waiting.includes(id)) {
                    let callback = eel._call_return_callbacks[id];
                    delete eel._call_return_callbacks[id];
                    if(callback.reject) {
                        callback.reject({errorText: 'The connection to Python was lost', errorTraceback: ''});
                    }
                }
            }

            // 1008: Python does not accept this website. Otherwise try again, for example after the computer slept.
            if(e.code !== 1008 && !eel._stopped && eel._attempts < 40) {
                eel._attempts += 1;
                setTimeout(eel._connect, 250);
            }
        };
    },

    _init: function() {
        eel._py_functions.forEach(eel._import_py_function);

        let start = function() {
            eel._position_window(window.location.pathname.substring(1));
            eel._connect();
        };

        window.addEventListener('pagehide', function() { eel._stopped = true; });
        // The page can come back from the browser's memory after "Back"
        window.addEventListener('pageshow', function(e) {
            if(e.persisted) {
                eel._stopped = false;
                eel._connect();
            }
        });

        if(document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', start);
        } else {
            start();    // eel.js was added to the page later
        }
    }
};

eel._init();

if(typeof require !== 'undefined'){
    // Avoid name collisions when using Electron, so jQuery etc work normally
    window.nodeRequire = require;
    delete window.require;
    delete window.exports;
    delete window.module;
}
