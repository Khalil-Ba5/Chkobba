"""Production entry point (Render):  python serve.py

eventlet must patch the standard library before anything else creates a lock
or a socket. Under gunicorn, gunicorn itself is the entry point and imports
logging (and its locks) long before the app's own monkey_patch() runs, which
is what eventlet's warning "1 RLock(s) were not greened" was about. Here the
patch is the first thing the process does; the app is served by eventlet's
own WSGI server through Flask-SocketIO, in one process (as gunicorn -w 1 was).

Local development can keep using:  python ui/app.py
"""
import eventlet

eventlet.monkey_patch()

import os  # noqa: E402

from ui.app import app, socketio  # noqa: E402

if __name__ == "__main__":
    from services import lifecycle
    lifecycle.install_signal_handlers(socketio, app.game_store)
    socketio.run(app, host=os.environ.get("HOST", "0.0.0.0"), port=int(os.environ.get("PORT", "5000")),
                 debug=False, use_reloader=False, log_output=False)
