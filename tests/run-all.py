# SPDX-License-Identifier: MIT
"""Run every check in this directory and report which failed.

None of them touch the pad: they feed recorded effects through the
translation and compare what would be sent. Run them after any change to
apex4ds4/triggers.py.

    python -I tests/run-all.py
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

suites = sorted(name for name in os.listdir(HERE)
                if name.endswith("_check.py"))
failed = []
for name in suites:
    done = subprocess.run([sys.executable, "-I", os.path.join(HERE, name),
                           ROOT], capture_output=True, text=True)
    print("%-20s %s" % (name, "ok" if done.returncode == 0 else "FAILED"))
    if done.returncode != 0:
        failed.append(name)
        print(done.stdout + done.stderr)

print("\n%d of %d passed" % (len(suites) - len(failed), len(suites)))
sys.exit(1 if failed else 0)
