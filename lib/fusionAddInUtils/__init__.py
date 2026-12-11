"""Minimal helpers in the style of Autodesk's add-in template."""

import os
import traceback

import adsk.core

app = adsk.core.Application.get()
ui = app.userInterface

_handlers = []
DEBUG = os.path.exists(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), ".debug"))


def log(message, level=adsk.core.LogLevels.InfoLogLevel, force_console=False):
    print(message)
    try:
        if DEBUG or force_console or level == adsk.core.LogLevels.ErrorLogLevel:
            app.log("[MTM] " + str(message), level, adsk.core.LogTypes.ConsoleLogType)
    except Exception:
        pass


def handle_error(name, show_message_box=False):
    msg = "Master Tool Manager error in %s:\n%s" % (name, traceback.format_exc())
    log(msg, adsk.core.LogLevels.ErrorLogLevel, True)
    if show_message_box:
        ui.messageBox(msg, "Master Tool Manager")


def add_handler(event, callback, *, name=None, local_handlers=None):
    """Wrap a plain function as a Fusion event handler and keep it alive."""
    module = {
        "CommandCreatedEvent": adsk.core.CommandCreatedEventHandler,
        "CommandEvent": adsk.core.CommandEventHandler,
        "HTMLEvent": adsk.core.HTMLEventHandler,
        "UserInterfaceGeneralEvent": adsk.core.UserInterfaceGeneralEventHandler,
        "DocumentEvent": adsk.core.DocumentEventHandler,
        "WorkspaceEvent": adsk.core.WorkspaceEventHandler,
        "CustomEvent": adsk.core.CustomEventHandler,
    }
    event_type = type(event).__name__
    base = module.get(event_type)
    if base is None:
        raise TypeError("Unsupported event type " + event_type)
    label = name or getattr(callback, "__name__", "handler")

    class _Handler(base):
        def __init__(self):
            super().__init__()

        def notify(self, args):
            try:
                callback(args)
            except Exception:
                handle_error(label)

    h = _Handler()
    event.add(h)
    (local_handlers if local_handlers is not None else _handlers).append((event, h))
    return h


def clear_handlers():
    for event, h in _handlers:
        try:
            event.remove(h)
        except Exception:
            pass
    _handlers.clear()
