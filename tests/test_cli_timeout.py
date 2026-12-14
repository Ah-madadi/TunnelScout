"""The CLI runner must never block past its timeout.

This guards a bug that only shows on a cold start: windscribe-cli spawns the GUI, the GUI
inherits the CLI's output handles, and with pipes that means subprocess.run() waits for a
handle that stays open for the life of the GUI. `timeout` is not bypassed - it fires only
once the last holder of the handle dies. Measured here with a 4-second timeout and a 30-second
child: returned after 30.1 seconds. The app sat in "Disconnecting" that whole time, and Stop
could not get through either, because the worker thread was blocked inside the call.
"""
import os
import sys
import tempfile
import threading
import time

import main


class FakeWorker:
    """Just enough of WindscribeWorker to own run_cli's state."""

    cli_cmd = sys.executable
    consecutive_timeouts = 0
    # run_cli serializes itself now, so the lock is part of the state it owns.
    _cli_lock = threading.Lock()

    def log(self, msg, tag="INFO"):
        pass


def _script(body):
    """A python file that behaves like the CLI; returns its absolute path."""
    d = tempfile.mkdtemp(prefix="ts_cli_test_")
    path = os.path.join(d, "cli.py")
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)
    return path


def test_a_child_holding_the_output_handle_does_not_hang_the_runner():
    """The real shape: the CLI exits, a process it started keeps the output handle."""
    path = _script(
        "import subprocess, sys, time\n"
        "print('Login: Logged in')\n"
        "sys.stdout.flush()\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "time.sleep(0.1)\n"
    )
    result = {}

    def call():
        started = time.time()
        code, out = main.WindscribeWorker.run_cli(FakeWorker(), [path], timeout=8)
        result.update(elapsed=time.time() - started, code=code, out=out)

    t = threading.Thread(target=call, daemon=True)
    t.start()
    t.join(timeout=20)
    assert not t.is_alive(), "run_cli blocked on an output handle held by a child process"
    assert result["elapsed"] < 5, f"took {result['elapsed']:.1f}s for a 100ms process"
    assert "Login: Logged in" in result["out"], result["out"]


def test_a_genuinely_hung_cli_still_returns_its_timeout():
    path = _script("import time\nwhile True: time.sleep(1)\n")
    started = time.time()
    code, out = main.WindscribeWorker.run_cli(FakeWorker(), [path], timeout=3)
    elapsed = time.time() - started
    assert (code, out) == (-1, ""), (code, out)
    assert elapsed < 10, f"a 3s timeout took {elapsed:.1f}s"
