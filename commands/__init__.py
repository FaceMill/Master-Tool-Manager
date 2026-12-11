from .toolManager import entry as toolManager

commands = [toolManager]


def start():
    for c in commands:
        c.start()


def stop():
    for c in commands:
        c.stop()
