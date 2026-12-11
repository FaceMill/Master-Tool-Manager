"""Master Tool Manager - Fusion add-in entry point."""

from . import commands
from .lib import fusionAddInUtils as futil


def run(context):
    try:
        commands.start()
    except Exception:
        futil.handle_error("run", show_message_box=True)


def stop(context):
    try:
        futil.clear_handlers()
        commands.stop()
    except Exception:
        futil.handle_error("stop")
