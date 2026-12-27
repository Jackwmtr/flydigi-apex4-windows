# SPDX-License-Identifier: MIT
"""Mirror everything printed into a file, because a daemon has no console.

Started by the scheduled task, the relay's output goes nowhere. That cost a
diagnosis here: the task fired at logon with the pad switched off, exited,
and the only evidence left was the scheduler's exit code -- the relay's own
explanation of itself had been thrown away.

So stdout and stderr are teed into `%APPDATA%\\flydigi-apex4\\relay.log`,
with a timestamp on every line. Both streams go into the SAME file, so a
traceback lands next to whatever was happening when it was raised.

Two limits, deliberately crude, because a log that needs administering is a
log that fills a disk:

  * the previous run is kept as `relay.log.1` and nothing older. A crash
    followed by a restart would otherwise erase the evidence of the crash.
  * past `SIZE_LIMIT` the file stops growing and says so once. A runaway
    loop printing per frame at 250 Hz should not take the disk with it.

libVIIPER's own `viiper[info]` lines do appear, which is not obvious: the
library is Go, and Go writing to the process's file descriptor would be below
Python's sys.stdout and invisible to a tee. It does not -- `viiper.py` hands
it a log callback and prints the lines itself, from one of the library's
threads. That is also why they are timestamped like everything else.
"""
import os
import sys
import time

DEFAULT_NAME = "relay.log"
SIZE_LIMIT = 8 * 1024 * 1024


class Tee:
    """Writes to the original stream and to a shared log handle."""

    def __init__(self, stream, handle, state, clock=None):
        self.stream = stream
        self.handle = handle
        # Shared between the stdout and stderr tees: one file, one byte
        # count, and one "am I at the start of a line" flag, or interleaved
        # output would grow two sets of timestamps in the middle of lines.
        self.state = state
        self.clock = clock or (lambda: time.strftime("%H:%M:%S"))

    def write(self, text):
        self.stream.write(text)
        if self.state["full"] or not text:
            return len(text)
        stamped = []
        for piece in text.splitlines(True):
            if self.state["fresh"]:
                stamped.append("[%s] " % self.clock())
            stamped.append(piece)
            self.state["fresh"] = piece.endswith(("\n", "\r"))
        out = "".join(stamped)
        self.state["size"] += len(out)
        if self.state["size"] > self.state["limit"]:
            self.state["full"] = True
            out += "\n[log stopped: over %d bytes]\n" % self.state["limit"]
        try:
            self.handle.write(out)
            # Flushed per write, not per buffer: this exists to survive a
            # process that is killed, and a buffered log of a crash is no log.
            self.handle.flush()
        except (OSError, ValueError):
            self.state["full"] = True
        return len(text)

    def flush(self):
        self.stream.flush()
        try:
            self.handle.flush()
        except (OSError, ValueError):
            pass

    def isatty(self):
        return self.stream.isatty()

    def fileno(self):
        return self.stream.fileno()


def resolve(setting, directory):
    """The log's path from the setting, or None for 'do not log'."""
    if setting is None or setting is False or setting == "":
        return None
    if setting is True:
        return os.path.join(directory, DEFAULT_NAME)
    return os.path.expanduser(str(setting))


def rotate(path):
    """Keep one previous run beside the new one."""
    previous = path + ".1"
    try:
        if os.path.exists(path):
            os.replace(path, previous)
    except OSError:
        pass


def start(path, limit=SIZE_LIMIT, clock=None):
    """Tee stdout and stderr into `path`. Returns the handle, or None."""
    if not path:
        return None
    try:
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        rotate(path)
        handle = open(path, "w", encoding="utf-8", errors="replace")
    # ValueError as well as OSError: a path with a null in it raises that one,
    # and a bad log setting must never be the reason there is no controller.
    except (OSError, ValueError) as exc:
        # Never fatal. Losing the log is a nuisance; refusing to relay the
        # controller because of it would be absurd.
        print("could not open the log %s: %s" % (path, exc))
        return None
    state = {"size": 0, "fresh": True, "full": False, "limit": limit}
    sys.stdout = Tee(sys.stdout, handle, state, clock)
    sys.stderr = Tee(sys.stderr, handle, state, clock)
    return handle
