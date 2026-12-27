# SPDX-License-Identifier: MIT
"""Keep the physical pad hidden, and check it on the way up.

Hiding the real pad is not a nicety. Everything the relay does rests on the
game seeing exactly ONE controller: leave the physical one visible and a game
binds to whichever it finds first, which is not decided by anything here. The
symptom is not an error -- it is aiming that is inverted, or weak, or triggers
that never click, with nothing in any log. Two sessions were spent chasing
exactly that before the cause turned out to be two pads answering at once.

What is hidden, and what is not:

  * every HID interface of the Apex 4, by device instance id. That includes
    the vendor collections (FFA0, FFEE). Hiding the gamepad collection alone
    is NOT enough -- measured here, Steam went on reporting the pad and
    responding to its buttons with the gamepad collection first hidden and
    then disabled outright, because it reads the vendor collection, which is
    the same one this relay reads.
  * the virtual DualSense is never touched. That is the controller games are
    supposed to find.

One interface is listed but cannot actually be hidden, and that is worth
knowing before chasing it: the pad's mouse collection (MI_01) belongs to the
Mouse setup class, and HidHide registers as an UpperFilter on HIDClass, so its
filter is not in that stack at all. Measured here -- the entry was added, the
list reported it, and the node went on opening for every process. It is listed
anyway, because the rule "every interface" has no exceptions to go stale, and
because it carries no gamepad buttons. If the pad ever starts moving the
cursor on its own, the remedy is to disable that node with pnputil.

Two things HidHide will let you do that break everything:

  * hiding the pad without allow-listing the interpreter that runs the relay
    first -- then the relay loses the pad too and there is no controller at
    all. `plan()` always registers the application before it hides anything.
  * allow-listing py.exe instead of python.exe. The launcher only starts the
    real interpreter; it is that process which opens the pad.

Writing to HidHide's lists needs administrator rights; reading them does not.
So an ordinary run checks and says exactly what to run, and an elevated one
(the scheduled task registers itself as elevated) simply fixes it.
"""
import ctypes
import os
import subprocess
import sys

from . import hidwin

CLI_NAME = "HidHideCLI.exe"

CLI_CANDIDATES = (
    r"C:\Program Files\Nefarius Software Solutions\HidHide\x64\HidHideCLI.exe",
    r"C:\Program Files\Nefarius Software Solutions\HidHide\x86\HidHideCLI.exe",
    r"C:\Program Files (x86)\Nefarius Software Solutions\HidHide\x86\HidHideCLI.exe",
)

# Windows hides a console window for a child process with this flag; without
# it every CLI call flashes a black box over whatever is in the foreground,
# and the relay makes several of these at startup.
CREATE_NO_WINDOW = 0x08000000


class HidHideError(RuntimeError):
    pass


def find_cli(extra=None):
    """Where HidHideCLI.exe is, or None."""
    for candidate in ([extra] if extra else []) + list(CLI_CANDIDATES):
        if candidate and os.path.isfile(candidate):
            return candidate
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        candidate = os.path.join(folder.strip('"'), CLI_NAME)
        if os.path.isfile(candidate):
            return candidate
    return None


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _run(cli, args):
    """Call the CLI and hand back its text. Never raises on a bad exit code."""
    try:
        done = subprocess.run(
            [cli] + list(args), capture_output=True, text=True,
            encoding="mbcs", errors="replace",
            creationflags=CREATE_NO_WINDOW)
    except OSError as exc:
        raise HidHideError("cannot run %s: %s" % (cli, exc))
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def _quoted(line, prefix):
    """--dev-hide "X" -> X, for the one line that starts with prefix."""
    line = line.strip()
    if not line.startswith(prefix):
        return None
    rest = line[len(prefix):].strip()
    if rest.startswith('"') and rest.endswith('"') and len(rest) >= 2:
        return rest[1:-1]
    return rest or None


def read_state(cli, run=_run):
    """What HidHide currently holds. Reading needs no elevation."""
    hidden, apps, cloak = [], [], False
    for args in (["--dev-list"], ["--app-list"], ["--cloak-state"]):
        code, text = run(cli, args)
        if code != 0 and not text:
            raise HidHideError("%s %s failed" % (CLI_NAME, " ".join(args)))
        for line in text.splitlines():
            value = _quoted(line, "--dev-hide")
            if value:
                hidden.append(value)
                continue
            value = _quoted(line, "--app-reg")
            if value:
                apps.append(value)
                continue
            if line.strip() == "--cloak-on":
                cloak = True
    return {"hidden": hidden, "apps": apps, "cloak": cloak}


def _same(a, b):
    """Windows device ids and paths differ only in case, never in meaning."""
    return a.strip().lower() == b.strip().lower()


def _missing(wanted, held):
    return [item for item in wanted
            if not any(_same(item, have) for have in held)]


def interpreter():
    """The executable that must be allow-listed: this very process.

    sys.executable rather than a guess: whatever started this is what holds
    the handle to the pad, and that is the only process HidHide has to let
    through.
    """
    return os.path.abspath(sys.executable)


def plan(state, instances, exe=None):
    """What would have to change. Application first, hiding second."""
    exe = exe or interpreter()
    return {
        "allow": None if any(_same(exe, app) for app in state["apps"]) else exe,
        "hide": _missing(instances, state["hidden"]),
        "cloak": not state["cloak"],
    }


def plan_is_empty(todo):
    return not todo["allow"] and not todo["hide"] and not todo["cloak"]


def apply_plan(cli, todo, run=_run):
    """Carry the plan out. Needs elevation; returns (action, ok, output)."""
    done = []
    # The application goes first, always. Hiding the pad from everything and
    # only then letting the relay back in leaves a window -- and if the
    # second step fails, a machine with no working controller.
    if todo["allow"]:
        code, text = run(cli, ["--app-reg", todo["allow"]])
        done.append(("allow " + todo["allow"], code == 0, text.strip()))
    for instance in todo["hide"]:
        code, text = run(cli, ["--dev-hide", instance])
        done.append(("hide " + instance, code == 0, text.strip()))
    if todo["cloak"]:
        code, text = run(cli, ["--cloak-on"])
        done.append(("cloak on", code == 0, text.strip()))
    return done


def release(cli, instances, run=_run):
    """Stop hiding these -- the reverse, for uninstalling."""
    done = []
    for instance in instances:
        code, text = run(cli, ["--dev-unhide", instance])
        done.append(("unhide " + instance, code == 0, text.strip()))
    return done


def enforce(vendor_id, product_id, cli=None, run=_run, admin=None,
            exe=None, script_hint=None):
    """Check, and fix it if we can. Returns lines to print.

    Never raises: a relay that will not start because a hiding tool is
    unhappy is worse than one that runs with a warning. The pad still works;
    what is at risk is only that a game might find the wrong controller.
    """
    lines = []
    cli = cli or find_cli()
    if cli is None:
        return ["HidHide: not installed -- a game may bind to the PHYSICAL pad",
                "         instead of the virtual one. Install it with:",
                "           install.ps1 -InstallHidHide"]
    admin = is_admin() if admin is None else admin
    try:
        instances = hidwin.instance_ids(vendor_id, product_id)
        state = read_state(cli, run)
    except (HidHideError, OSError) as exc:
        return ["HidHide: could not be checked (%s); carrying on" % exc]
    if not instances:
        # Either the pad is gone -- the relay says so for itself -- or it is
        # hidden from THIS process too, which means the allow-list is wrong.
        return ["HidHide: no interfaces of %04x:%04x are visible to this "
                "process" % (vendor_id, product_id)]

    todo = plan(state, instances, exe)
    if plan_is_empty(todo):
        return ["HidHide: pad hidden from other programs (%d interfaces)"
                % len(instances)]

    if not admin:
        lines.append("HidHide: the physical pad is NOT fully hidden -- a game "
                     "may bind to it")
        for instance in todo["hide"]:
            lines.append("         exposed: %s" % instance)
        if todo["allow"]:
            lines.append("         not allow-listed: %s" % todo["allow"])
        if todo["cloak"]:
            lines.append("         device hiding is switched off")
        lines.append("         fixing it needs elevation. In an admin "
                     "PowerShell:")
        lines.append("           %s" % (script_hint or
                                        "install.ps1 -Hide"))
        return lines

    for action, ok, text in apply_plan(cli, todo, run):
        lines.append("HidHide: %s%s" % (action, "" if ok else " FAILED"))
        if not ok and text:
            lines.append("         %s" % text.splitlines()[0])
    after = plan(read_state(cli, run), instances, exe)
    if plan_is_empty(after):
        lines.append("HidHide: pad hidden from other programs (%d interfaces)"
                     % len(instances))
    else:
        lines.append("HidHide: still not hidden after trying -- see above")
    return lines


def stale_entries(state, vendor_id, product_id):
    """Everything in the hide list that belongs to this pad.

    Including entries for ports it is not plugged into now: a rule names one
    instance, so moving the dongle to another socket leaves the old rule
    behind and adds a new one. They are harmless but they accumulate, and on
    the way out they should all go.
    """
    want = ("vid_%04x" % vendor_id, "pid_%04x" % product_id)
    return [item for item in state["hidden"]
            if all(piece in item.lower() for piece in want)]


def main(argv=None):
    """`python -m apex4ds4.hidhide [check|hide|unhide]`, for install.ps1."""
    from . import legacy

    argv = list(sys.argv[1:] if argv is None else argv)
    action = (argv[0] if argv else "check").lower()
    if action not in ("check", "hide", "unhide"):
        print("usage: python -m apex4ds4.hidhide [check|hide|unhide]")
        return 2

    cli = find_cli()
    if cli is None:
        print("HidHide is not installed. install.ps1 -InstallHidHide")
        return 1
    vid, pid = legacy.VENDOR_ID, legacy.PRODUCT_ID

    if action == "unhide":
        if not is_admin():
            print("unhiding needs an elevated prompt")
            return 1
        entries = stale_entries(read_state(cli), vid, pid)
        if not entries:
            print("nothing of %04x:%04x is hidden" % (vid, pid))
            return 0
        for name, ok, text in release(cli, entries):
            print("%s%s" % (name, "" if ok else "  FAILED " + text))
        return 0

    # check and hide differ only in whether we are allowed to act: enforce
    # fixes what it can when elevated and explains itself when it cannot.
    for line in enforce(vid, pid, cli=cli,
                        admin=is_admin() and action == "hide"):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
