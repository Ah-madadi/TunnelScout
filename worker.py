"""The test loop: disconnect, connect, settle, ping - one route at a time.

Lifted out of main.py unchanged. The only mechanical difference is that every module-level name it
uses is read through `host` instead of being a bare global: main.py sets `host` to itself, so a test
that patches main.LOCATIONS_FILE, main.subprocess or main.PingRunner still redirects this file.

That indirection is not decoration. A plain `from main import LOCATIONS_FILE` would capture the value
at import time and a monkeypatched path would never be seen - the run would read the user's real
data directory while the test believed it had redirected it.
"""


import docker_pool as _docker_pool

host = None     # set by main.py to the main module itself


class WindscribeWorker:
    # Steps of one test, as shown in the UI.
    DISCONNECT, CONNECT, SETTLE, PING, SPEED = range(5)

    def __init__(self, app_instance, cli_cmd=None):
        cli_cmd = host.DEFAULT_CLI if cli_cmd is None else cli_cmd
        self.app = app_instance
        self.db = host.DatabaseManager(app=app_instance)
        self.pinger = host.PingRunner()
        self.stop_event = host.threading.Event()
        # Guards running/stop_event and the thread launch. Two fast clicks on Start used to put two
        # _run threads on one worker: both drove the same CLI, and the second one's cleanup cleared
        # running while the first was still testing. ponytail: one lock for the whole job state,
        # split it only if a job ever needs to be started while another is stopping.
        self._state_lock = host.threading.Lock()
        # One CLI call at a time. run_cli keeps a single output file, so two concurrent calls
        # truncated each other's and one read the other's stdout: a firewall toggle fired while
        # an IP rotation was in flight parsed the rotation text and reported the wrong state.
        self._cli_lock = host.threading.Lock()
        self.running = False
        self.cli_cmd = cli_cmd
        self.consecutive_timeouts = 0
        self._docker_pool = None

    # -- helpers (all UI access goes through app.post, never touches widgets directly) --
    def log(self, msg, tag="INFO"):
        """Never let a log line break the thing being logged about.

        wait_for_connection must be able to report a stall from a worker that has no UI attached
        (tests, and the moment a window is being destroyed); raising here turns a slow route into a
        crash.
        """
        app = getattr(self, "app", None)
        if app is None:
            return
        try:
            app.post(app.log_message, msg, tag)
        except Exception:
            pass

    def phase(self, idx, state, secs=None, label_text=None):
        if label_text is not None:
            self.app.post(self.app.set_phase, idx, state, secs, label_text)
        else:
            self.app.post(self.app.set_phase, idx, state, secs)

    def run_cli(self, args, timeout=30):
        """Runs the client CLI and returns (code, stdout). Never blocks past `timeout`.

        stdout/stderr go to a FILE, not a pipe. With capture_output=True, subprocess.run() waits
        for the pipe to reach EOF as well as for the CLI to exit, and a child the CLI leaves
        behind inherits that pipe - so the wait lasts as long as that child does. Measured here:
        a 4-second timeout returned after 30 seconds because a surviving child held the handle,
        and the app sat in "Disconnecting" the whole time with no way for Stop to get in.

        One file per worker, reopened and truncated per call. A per-call temp file leaked
        whenever a child still held it, because Windows refuses to delete an open file and the
        cleanup below swallows the error.
        """
        with self._cli_lock:
            cmd = [self.cli_cmd] + args
            if getattr(self, "_cli_out_path", None) is None:
                fd, self._cli_out_path = host.tempfile.mkstemp(prefix="ts_cli_", suffix=".log")
                host.os.close(fd)
            try:
                with open(self._cli_out_path, "w", encoding="utf-8", errors="replace") as out_f:
                    result = host.subprocess.run(cmd, stdout=out_f, stderr=host.subprocess.STDOUT,
                                            timeout=timeout, **host.hidden_process_kwargs())
                self.consecutive_timeouts = 0
                with open(self._cli_out_path, encoding="utf-8", errors="replace") as f:
                    return result.returncode, f.read()
            except host.subprocess.TimeoutExpired:
                self.consecutive_timeouts += 1
                self.log(f"CLI did not answer within {timeout}s: {' '.join(args)}", "WARN")
                return -1, ""
            except Exception as e:
                self.consecutive_timeouts = 0
                self.log(f"CLI Error: {e}", "FAILURE")
                return -1, ""

    def probe_status(self, timeout=6):
        """A read-only `status` call for callers outside the run loop.

        run_cli() is the run loop's runner: it reuses this worker's output file and moves
        consecutive_timeouts. A background poll that used it would corrupt both - a hung probe
        would count towards HUNG_TIMEOUT_STREAK and could truncate a sweep's own output. This
        answers one question and leaves no trace.
        """
        try:
            result = host.subprocess.run(
                [self.cli_cmd, "status"], capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=timeout, **host.hidden_process_kwargs())
            return result.stdout or ""
        except Exception:
            return ""

    def cleanup(self):
        """Removes the CLI output file this worker kept open. Safe to call at any point.

        Windows refuses to delete a file another process still holds, so this can fail while a
        Windscribe child is alive - it is a tidiness step, not a correctness one, and it must never
        be the reason a close handler raises.
        """
        path = getattr(self, "_cli_out_path", None)
        self._cli_out_path = None
        pool = getattr(self, "_docker_pool", None)
        if pool is not None:
            self._docker_pool = None
            try:
                pool.cleanup()
            except Exception:
                pass
        if not path:
            return
        try:
            host.os.remove(path)
        except OSError:
            pass

    def engine_is_hung(self):
        """True when the CLI has stopped answering altogether.

        A dead GUI makes windscribe-cli block rather than fail, so the only symptom is a run of
        timeouts with no output. That is a dead end just like the Error-6 status text, and the same
        restart clears it - but nothing else here would notice it.
        """
        return self.consecutive_timeouts >= host.HUNG_TIMEOUT_STREAK

    @staticmethod
    def is_connected_output(out):
        """True only for a usable tunnel.

        Delegates to diagnostics.parse_cli_status. The verdict rules lived in two places - here
        and in the parser - and the parser judges the Connection line itself instead of any line
        that happens to contain the word, which is the stricter reading of the same rule.
        """
        return bool(host.diag.parse_cli_status(out)["connected"])

    @staticmethod
    def connected_server(out):
        """The server Windscribe actually connected to, e.g. 'Melbourne - Yarra'; '' if unknown."""
        return host.diag.parse_cli_status(out)["server"]


    def wait_for_connection(self, start_time, timeout, stable_reads=3):
        """Windscribe reports 'Connected' while the tunnel is still flapping, so one reading is not
        proof: the same verdict has to hold for `stable_reads` consecutive polls.

        Consequence worth knowing: a connection that arrives less than ~stable_reads seconds before
        the timeout is rejected, and the recorded connect time includes those confirmation polls. Both
        are deliberate - a route that cannot hold for three seconds is not one to recommend.

        A request that Windscribe never picked up is detected early: when the status never shows
        "Connecting to", the client dropped the request (a modal is open, or it is still starting up)
        and waiting out the full timeout records a failure that says nothing about the route.

        `start_time` must come from self.now(), the same clock this method reads.
        """
        seen = 0
        picked_up = False
        ever_connected = False
        checking = False
        bare_connecting = 0                  # consecutive readings of a bare "Connecting"
        give_up_at = start_time + min(timeout, host.DROPPED_REQUEST_GRACE)
        # The user's timeout is a budget for the handshake to *start*, not a hard cap on a route that
        # is demonstrably in the middle of Windscribe's own tunnel test. Two numbers bound the wait:
        # the user's timeout, and MAX_ROUTE_SECONDS as a backstop so one pathological route cannot
        # stall a 7000-test run.
        grace_until = None
        checking_until = None
        while True:
            now = self.now()
            extra = max(filter(None, (grace_until, checking_until)), default=None)
            if now - start_time >= timeout and (extra is None or now >= extra):
                if ever_connected and grace_until is None:
                    # A fresh window from *now*, not from the deadline. If the tunnel test pushed the
                    # clock past start+timeout, "start + timeout + grace" is already in the past and
                    # the window would open expired - the deadline check above would fall straight
                    # through to the return on the next pass.
                    grace_until = min(now + host.CONNECT_GRACE_SECONDS,
                                      start_time + host.MAX_ROUTE_SECONDS)
                    self.log("Still confirming the connection; waiting a moment longer.", "WARN")
                    continue
                return False, 0.0
            _, out = self.run_cli(["status"])
            up = out.upper()
            if "CONNECTING TO" in up or "CONNECTED TO" in up:
                picked_up = True
            # Two different "Connecting" states, and the difference is the city name. "Connecting to
            # Cleveland - King James" means the client is trying that server; a bare "Connecting"
            # means it has let go of the server. A brief dip is a retry - measured here, the working
            # route fell back to bare "Connecting" for about two seconds and then resumed its tunnel
            # test - but it never comes back: after a failed test the status stays on that bare word
            # indefinitely. So the word is the give-up signal only once it persists.
            if picked_up and checking and "CONNECTING TO" not in up and "CONNECTED TO" not in up \
                    and "CONNECTING" in up:
                bare_connecting += 1
                if bare_connecting >= host.DROPPED_SERVER_READS:
                    self.log("Windscribe dropped this server; the route is not usable.", "FAILURE")
                    return False, 0.0
            else:
                bare_connecting = 0
            if "CHECKING THE CONNECTION" in up:
                checking = True
                # The tunnel test itself is the client's verdict and it is worth waiting for: a route
                # that passes reaches "Connected" a few seconds later, and one that fails drops to
                # Disconnected. While it runs, the user's timeout is not a reason to stop - measured
                # here, a working route needed 53s end to end and was being cut at 30. Counted from
                # the last "checking" reading, so a fresh test extends the window.
                checking_until = min(self.now() + host.TUNNEL_TEST_GRACE, start_time + host.MAX_ROUTE_SECONDS)
            # A bare "Connecting" after the tunnel test is Windscribe retrying, not giving up: the
            # measured sequence for a slow-but-working route is connecting, 12s of checking, two
            # seconds back at Connecting, then 26s of checking again before it settles. Treating
            # that dip as a failure - which an earlier rule did - killed exactly the routes worth
            # keeping. The client's only unambiguous verdict is "Disconnected", checked below.
            connected_now = self.is_connected_output(out)
            ever_connected = ever_connected or connected_now
            seen = seen + 1 if connected_now else 0
            if seen >= stable_reads:
                return True, self.now() - start_time
            # "Disconnected" is the client's own verdict, and it arrives well before any timeout we
            # could pick: a route that never got as far as a tunnel test ends here at ~18s, and one
            # that failed the test ends here too. Both used to burn the rest of the budget because
            # only the "checking" pattern was recognised. Waiting past this point tests nothing.
            if picked_up and "DISCONNECTED" in up:
                self.log("Windscribe gave up on this route.", "FAILURE")
                return False, 0.0
            if not picked_up and self.now() >= give_up_at:
                return False, 0.0          # the request went nowhere; do not burn the timeout
            if self.stop_event.wait(1):
                return False, 0.0

    def tunnel_carries_traffic(self, ping_host, ping_count, expected=None):
        """The only honest proof of a connection: a reply that comes back while the tunnel is up.

        Status text alone is not enough - Windscribe shows 'Connected' while the WireGuard handshake
        keeps dying - and a ping alone is not enough either, because as soon as the tunnel drops its
        routes the ping silently goes out over the physical link and succeeds. So the status has to
        read connected both before and after the ping.

        A status read that cannot be read at all is not evidence of a drop: run_cli returns (-1, "")
        when the CLI itself times out, which happens under load. Only a readable, non-connected
        status counts as "the tunnel died", so a CLI hiccup cannot throw away a good ping.

        `expected` is the 'City - Nickname' the caller asked for. When Windscribe lands on a different
        server the test does not describe the route the user picked, so it is not a success either.
        """
        before = self.read_status()
        if not self.is_connected_output(before):
            return False, None, "not connected before the ping"
        if expected:
            actual = self.connected_server(before)
            if host.is_different_server(actual, expected):
                return False, None, f"connected to {actual} instead of {expected}"
        result, err = self.pinger.run(ping_host, ping_count)
        if not self.status_reads_connected():
            return False, result, "the connection dropped during the ping"
        if result:
            return True, result, None
        return False, None, err

    def read_status(self, retries=1):
        """The text of a status the CLI actually produced, or "" if it never answered.

        One timed-out read says nothing about the tunnel, so it is retried once before giving up.
        The first read in tunnel_carries_traffic needs this as much as the one after the ping.
        """
        for _ in range(retries + 1):
            code, out = self.run_cli(["status"])
            if code == -1 and not out:
                continue
            return out
        return ""

    def read_full_status(self, retries=1):
        """Return structured Windscribe status fields via `diagnostics.parse_cli_status`."""
        info = host.diag.parse_cli_status(self.read_status(retries=retries))
        info["active_awg"] = host.diag.read_active_amneziawg()
        return info

    def read_active_amneziawg(self):
        """Return {'id': str, 'name': str} for the active AmneziaWG preset from client.log."""
        return host.diag.read_active_amneziawg()

    def set_firewall(self, on):
        """Toggle Windscribe firewall on or off; returns (ok, output)."""
        arg = "on" if on else "off"
        code, out = self.run_cli(["firewall", arg], timeout=15)
        return code == 0, out

    def rotate_ip(self):
        """Request a VPN IP rotation on the active server; returns (ok, message)."""
        code, out = self.run_cli(["ip", "rotate"], timeout=20)
        return code == 0, (out or "").strip()

    def read_amneziawg_presets(self):
        """Return clean list of AmneziaWG anti-censorship presets supported by the client."""
        code, out = self.run_cli(["amneziawg"], timeout=10)
        if code != 0 and not out:
            return []
        return host.diag.parse_amneziawg_presets(out)

    def engine_is_dead(self, status_out):
        """Either the Error-6 text or a CLI that stopped answering: both end at the same restart."""
        return self.engine_is_stuck(status_out) or self.engine_is_hung()

    def status_reads_connected(self, retries=1):
        """True when a *readable* status says connected. An unreadable read is retried, not judged.

        Returns False only on a status the CLI actually produced and that does not say connected, so
        a timeout cannot be mistaken for a dropped tunnel. read_status() holds the retry loop; an
        empty result means the CLI never answered, which is not a "connected" verdict either.
        """
        return self.is_connected_output(self.read_status(retries))

    @staticmethod
    def is_disconnected_output(out):
        """True when the tunnel is down. An error state also means nothing is connected.

        The CLI can stop answering with 'Disconnected' and say
        'Connection: Error: A required VPN process is not responding' instead, after the OpenVPN
        engine has died. No tunnel exists in that state either, so treating it as "still connected"
        made ensure_disconnected() burn five full retries and then skip every single test.
        """
        up = out.upper()
        return "DISCONNECTED" in up or "CONNECTION:  ERROR" in up or "CONNECTION: ERROR" in up

    @staticmethod
    def engine_is_stuck(out):
        """True when Windscribe's own engine is dead and no amount of retrying will help.

        Seen on this machine after an Error 6: 'disconnect', 'firewall off' and fresh 'connect'
        calls all leave the client at
        'Connection:  Error: A required VPN process is not responding' until the GUI is restarted.
        """
        up = out.upper()
        return "VPN PROCESS IS NOT RESPONDING" in up

    def read_favourites(self):
        """The user's favourited servers, as (city, nickname) pairs.

        `windscribe-cli locations fav` needs the app to be running and signed in, so a failure here is
        reported to the caller instead of being swallowed: an empty list would silently clear the
        filter and look like "you have no favourites".

        A clean exit with no output is NOT a failure - it means the account has no favourites yet.
        Only a CLI that never answered (code -1) or printed an error is reported as one.
        """
        code, out = self.run_cli(["locations", "fav"], timeout=20)
        if code == -1:
            return None, "the CLI did not answer"
        if out.strip().lower().startswith("error"):
            return None, out.strip().splitlines()[0]
        return host.parse_favourites(out), None

    def refresh_favourites_async(self, app, on_done):
        """Reads the favourites off the UI thread and calls on_done(keys, error) on it.

        The keys are the ones the location list uses, so the picker can compare them directly. A
        favourite whose server is not in the list is dropped rather than kept as a dangling key.
        """
        def work():
            favourites, error = self.read_favourites()
            if error:
                app.post(on_done, None, error)
                return
            keys = host.favourite_keys(host.LocationManager.load_locations(), favourites)
            app.post(on_done, keys, None)

        host.threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def windscribe_gui_running():
        """True when Windscribe's GUI process exists, without adding a dependency for it.

        tasklist on Windows, pgrep elsewhere - both ship with the OS.
        """
        if host.IS_WINDOWS:
            out = host.subprocess.run(["tasklist", "/FI", "IMAGENAME eq Windscribe.exe", "/NH"],
                                 capture_output=True, text=True, errors="replace",
                                 **host.hidden_process_kwargs()).stdout
            return "windscribe.exe" in out.lower()
        out = host.subprocess.run(["pgrep", "-f", "Windscribe"], capture_output=True, text=True).stdout
        return bool(out.strip())

    @staticmethod
    def minimize_windscribe_gui():
        """Minimizes visible Windscribe Desktop GUI windows on Windows so TunnelScout stays primary."""
        if not getattr(host, "IS_WINDOWS", False) or host.os.environ.get("PYTEST_CURRENT_TEST"):
            return False
        try:
            import ctypes
            import ctypes.wintypes as wt
            res = host.subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq Windscribe.exe", "/FO", "CSV", "/NH"],
                capture_output=True, text=True, errors="replace", timeout=3,
                **host.hidden_process_kwargs(),
            )
            pids = set()
            for line in (res.stdout or "").splitlines():
                parts = [p.strip('" ') for p in line.split(",")]
                if len(parts) >= 2 and parts[0].lower() == "windscribe.exe" and parts[1].isdigit():
                    pids.add(int(parts[1]))
            if not pids:
                return False
            user32 = ctypes.windll.user32
            minimized = False

            def _enum_cb(hwnd, _lp):
                nonlocal minimized
                if not user32.IsWindowVisible(hwnd) or user32.GetWindowTextLengthW(hwnd) <= 0:
                    return True
                pid = wt.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value in pids and not user32.IsIconic(hwnd):
                    user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
                    minimized = True
                return True

            cb_type = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
            user32.EnumWindows(cb_type(_enum_cb), 0)
            return minimized
        except Exception:
            return False

    def wait_until_accepts_connect(self, target, route, attempts=5, probe_seconds=6):
        """True once a connect request actually takes effect after a restart.

        "Disconnected" is NOT a readiness signal: the client answers that while it is still starting up
        and still dropping the connect requests it receives. That produced a 25-second timeout recorded
        as a route failure for a client that was healthy a moment later (the user connected by hand in
        8.4 s).

        So the probe sends a real connect and watches the status for a transition out of the
        disconnected state. On success the connection is torn down - the caller is about to connect
        anyway - and True is returned.
        """
        for _ in range(attempts):
            if self.stop_event.is_set():
                return False
            self.run_cli(["connect", "-n", target, route], timeout=30)
            deadline = self.now() + probe_seconds
            while self.now() < deadline:
                if self.stop_event.wait(1):
                    return False
                _, out = self.run_cli(["status"], timeout=10)
                up = out.upper()
                if "CONNECTING TO" in up or "CONNECTED TO" in up:
                    self.run_cli(["disconnect"])
                    return True
                if self.stop_event.is_set() or self.stop_event.wait(1):
                    return False
            # Still nothing: the request was dropped. Let the client settle and try again.
            self.stop_event.wait(2)
        return False

    @staticmethod
    def now():
        """Indirection so a test can drive the clock instead of sleeping through it."""
        return host.time.time()

    def recover_engine(self, wait_seconds=60):
        """Restart Windscribe's GUI and wait for the CLI to answer normally again.

        Measured on this machine: killing only the GUI and starting it again restores
        'Connection:  Disconnected' and keeps the account logged in, in about 12 s. The service is
        left alone (it holds the adapters); the GUI is the process that dies after an Error 6.

        The CLI must NOT be called while the GUI is down - it hangs instead of failing (a status
        call sat for over four minutes), so this waits for the process first, and every probe uses
        a short timeout of its own.
        """
        gui = self.cli_cmd.replace("windscribe-cli.exe", "Windscribe.exe")
        if not host.os.path.exists(gui):
            # A custom install path points at its own cli; fall back to the default layout.
            gui = host.DEFAULT_CLI.replace("windscribe-cli.exe", "Windscribe.exe")
        if not host.os.path.exists(gui):
            self.log(f"Cannot restart Windscribe: {gui} not found.", "FAILURE")
            return False

        self.log("Restarting Windscribe to clear the stuck VPN engine...", "WARN")
        if host.IS_WINDOWS:
            host.subprocess.run(["taskkill", "/IM", "Windscribe.exe", "/F"],
                           capture_output=True, **host.hidden_process_kwargs())
        else:
            host.subprocess.run(["pkill", "-f", "Windscribe"], capture_output=True)

        # Wait for the old process to actually leave before starting the new one.
        gone = host.time.time() + 15
        while host.time.time() < gone and self.windscribe_gui_running():
            host.time.sleep(1)

        try:
            if host.IS_WINDOWS:
                si = host.subprocess.STARTUPINFO()
                si.dwFlags |= host.subprocess.STARTF_USESHOWWINDOW
                si.wShowWindow = 7  # SW_SHOWMINNOACTIVE
                host.subprocess.Popen([gui], startupinfo=si, **host.hidden_process_kwargs())
            else:
                host.subprocess.Popen([gui])
        except OSError as e:
            self.log(f"Could not start Windscribe: {e}", "FAILURE")
            return False

        # Do not poke the CLI until the GUI is back: with it dead the call blocks for minutes.
        deadline = host.time.time() + wait_seconds
        while host.time.time() < deadline:
            if self.stop_event.wait(3):
                return False
            if not self.windscribe_gui_running():
                continue
            code, out = self.run_cli(["status"], timeout=10)
            if code != -1 and self.is_disconnected_output(out):
                self.log("Windscribe is answering again.", "SUCCESS")
                self.minimize_windscribe_gui()
                return True
        self.log("Windscribe did not come back in time.", "FAILURE")
        return False

    def ensure_disconnected(self):
        """True once the client reports it is disconnected - and quick about giving up.

        Two things matter here. Stop is checked BETWEEN calls, not only after them, so a user
        who pressed it is not made to sit through three more timeouts before the worker notices.
        And the timeouts are short: this runs at the top of every test, so a client that is
        merely slow must not turn one route into minutes. Measured on this machine a warm CLI
        answers in about 0.17 s; 10 s is already generous, and five of those plus the waits is a
        hard ceiling of a minute rather than the seven and a half minutes it used to allow.
        """
        started = host.time.time()
        for attempt in range(3):
            if self.stop_event.is_set():
                self.log("Stop pressed; abandoning the disconnect.", "WARN")
                return False
            _, out = self.run_cli(["status"], timeout=10)
            self.log(f"Disconnect check {attempt + 1}/3: "
                     f"{'disconnected' if self.is_disconnected_output(out) else 'still connected'}"
                     f" ({host.time.time() - started:.0f}s)", "INFO")
            # A dead engine also reads as "nothing is tunnelled", so there is nothing to disconnect.
            # Recovery is deliberately NOT done here: this runs at the top of every test, and
            # restarting Windscribe from here would bypass MAX_STUCK_RECOVERIES and turn a stuck
            # client into one restart per test. The batch loop owns that decision.
            if self.is_disconnected_output(out):
                return True
            if self.engine_is_hung():
                self.log("CLI stopped answering; leaving the disconnect to the run loop.", "WARN")
                return False
            if self.stop_event.is_set():
                self.log("Stop pressed; abandoning the disconnect.", "WARN")
                return False
            self.run_cli(["firewall", "off"], timeout=10)
            if self.engine_is_hung():
                return False
            if self.stop_event.is_set():
                return False
            self.run_cli(["disconnect"], timeout=10)
            if self.stop_event.wait(2):
                return False
        if self.stop_event.is_set():
            self.log("Stop pressed; abandoning the disconnect.", "WARN")
            return False
        _, out = self.run_cli(["status"], timeout=10)
        done = self.is_disconnected_output(out)
        self.log(f"Disconnect gave up after {host.time.time() - started:.0f}s: "
                 f"{'clean' if done else 'still connected'}", "WARN" if not done else "INFO")
        return done

    # -- job control --
    def report_paid_skips(self, count):
        """Says how many routes a Free account made us drop.

        Those routes were skipped silently, so the step counter appeared to jump - a 48-test
        batch finished having attempted roughly half of it, and nothing said why. A run that
        does less than it promised has to say so.
        """
        if not count:
            return
        self.log(f"Skipped {count} paid-only servers for this Free account.", "WARN")

    def start(self, work_plan, opts):
        """Launch one batch run. False when a job is already in flight.

        Checked under the lock: a second click a millisecond later would otherwise read
        running=False before the first thread set it and start a duplicate.
        """
        with self._state_lock:
            if self.running:
                return False
            self.stop_event.clear()
            self.running = True
            host.threading.Thread(target=self._run, args=(work_plan, opts), daemon=True).start()
            return True

    def stop(self):
        self.stop_event.set()
        pool = getattr(self, "_docker_pool", None)
        if pool is not None:
            pool.stop_event.set()
        self.log("Stopping after the current step...", "WARN")

    def connect_to(self, result, timeout, ping_host="1.1.1.1", settle=0, ping_count=3,
                   quality_check=False):
        """Connects to a single route picked from the results. False when already busy."""
        with self._state_lock:
            if self.running:
                return False
            self.stop_event.clear()
            self.running = True
            host.threading.Thread(
                target=self._connect_one,
                args=(result, timeout, ping_host, settle, ping_count),
                kwargs={"quality_check": bool(quality_check)},
                daemon=True,
            ).start()
            return True

    def disconnect(self):
        """Disconnect the client. False when another action is already in flight."""
        with self._state_lock:
            if self.running:
                return False
            self.stop_event.clear()
            self.running = True
            host.threading.Thread(target=self._disconnect, daemon=True).start()
            return True

    def settle_and_ping(self, ping_host, ping_count, settle, expected):
        """Settle, ping, and log the measurement. One implementation for every entry point.

        Both _run and _connect_one do exactly this, and they had already drifted apart once: a
        single Connect skipped Settle entirely and posted the ping to the UI twice. Returns
        (carried, ping_result, err).
        """
        if settle > 0:
            self.phase(self.SETTLE, "active")
            self.stop_event.wait(settle)
            self.phase(self.SETTLE, "done", settle)
        else:
            self.phase(self.SETTLE, "skip")

        self.phase(self.PING, "active")
        t_ping = host.time.time()
        carried, result, err = self.tunnel_carries_traffic(ping_host, ping_count, expected=expected)
        self.phase(self.PING, "done" if carried else "fail", host.time.time() - t_ping)
        self.app.post(self.app.set_ping, result)
        if isinstance(result, dict):
            self.log(f"Ping avg {result['avg']:.0f} ms (min {result['min']:.0f} / "
                     f"max {result['max']:.0f}), loss {result['loss']:.0f}%", "INFO")
        else:
            self.log(f"Ping failed: {err}", "WARN")
        return carried, result, err

    def _connect_one(self, r, timeout, ping_host="1.1.1.1", settle=0, ping_count=3,
                     quality_check=False):
        """Connects to one route and proves it carries traffic.

        The phase order deliberately mirrors _run's: Connect finishes the moment the client reports
        connected, then Settle, then Ping, then optional HTTPS Quality/Speed.
        """
        connected = False
        attempted = False
        duration = 0.0
        ping_res = None
        speed_mbps = None
        status_str = "FAILURE"
        reason = ""
        err = ""
        route = f"{r['proto']}:{r['port']}"
        try:
            self.log(f"Connecting to {r['city']} via {route}", "HEADER")
            self.phase(self.DISCONNECT, "active")
            t0 = host.time.time()
            if not self.ensure_disconnected():
                self.phase(self.DISCONNECT, "fail")
                self.log("Could not disconnect the current session first.", "FAILURE")
                return
            self.phase(self.DISCONNECT, "done", host.time.time() - t0)

            self.phase(self.CONNECT, "active")
            start_ts = self.now()
            result_loc = {"city": r["city"], "location": r.get("node", ""), "country": r.get("country", "")}
            client_log_off = host.diag.client_log_offset()
            attempted = True
            self.run_cli(["connect", "-n", host.connect_target(result_loc), route], timeout=timeout + 15)
            connected, duration = self.wait_for_connection(start_ts, timeout)
            expected = host.cli_server_name(r["city"], r.get("node", ""))

            # Stop pressed while the handshake was in flight: the user abandoned this route, so
            # there is no verdict to record. Without this it fell through to the failure branch,
            # wrote a FAILURE row and showed a red toast for something nobody asked to finish.
            if not connected and self.stop_event.is_set():
                self.log("Stopped while connecting; this test was not recorded.", "WARN")
                self.phase(self.CONNECT, "skip")
                self.run_cli(["disconnect"])
                attempted = False
                return

            if not connected:
                reason = host.diag.classify_failure(
                    host.diag.read_client_log_since(client_log_off), status_str, err or "")
                self.phase(self.CONNECT, "fail", timeout)
                self.log(f"Could not connect to {r['city']} via {route}{host.failure_suffix(reason)}", "FAILURE")
                # Leave nothing half-connected behind: the next action should not inherit this route.
                self.run_cli(["disconnect"])
                return

            self.phase(self.CONNECT, "done", duration)
            self.log(f"Connected to {r['city']} via {route} in {duration:.2f}s", "SUCCESS")

            carried, ping_res, err = self.settle_and_ping(ping_host, ping_count, settle, expected)

            if not carried and self.stop_event.is_set():
                # Same reasoning: Stop during the ping is the user leaving, not a dropped tunnel.
                self.log("Stopped while pinging; this test was not recorded.", "WARN")
                self.run_cli(["disconnect"])
                attempted = False
                return

            # "Connected" with no reply is the flapping case: the tunnel is up while the handshake
            # keeps dying. Ping already carries the fail phase, so Connect is not touched again.
            if carried:
                status_str = "SUCCESS"
                net_mod = getattr(host, "_net", None)
                if (
                    quality_check
                    and net_mod is not None
                    and hasattr(net_mod, "measure_tunnel_quality")
                ):
                    self.phase(self.SPEED, "active")
                    try:
                        q = net_mod.measure_tunnel_quality()
                    except Exception:
                        q = None
                    if isinstance(q, dict) and q.get("mbps") is not None:
                        speed_mbps = q["mbps"]
                        ttfb_ms = q.get("ttfb_ms") or 0.0
                        self.phase(self.SPEED, "done", None, f"{speed_mbps:.1f} {host.t('mbps')}")
                        self.log(f"Quality check: {speed_mbps:.2f} Mbps (TTFB {ttfb_ms:.0f} ms)", "INFO")
                    else:
                        self.phase(self.SPEED, "fail", None, host.t("no_https"))
            else:
                connected = False
                status_str = "DROPPED"
                reason = host.diag.classify_failure(
                    host.diag.read_client_log_since(client_log_off), status_str, err or "")
                self.log(f"{r['city']} via {route} reports connected but carries no traffic"
                         f"{host.failure_suffix(reason)}", "FAILURE")
                self.run_cli(["disconnect"])
        except Exception as e:
            self.log(f"Critical Error: {e}", "FAILURE")
        finally:
            self.running = False
            kw = dict(ping_res=ping_res, duration=duration, status_str=status_str,
                      reason=reason, attempted=attempted)
            if speed_mbps is not None:
                kw["speed_mbps"] = speed_mbps
            self.app.post(self.app.manual_connect_finished, r, connected, **kw)

    def _disconnect(self):
        done = False
        try:
            done = self.ensure_disconnected()
            self.log("Disconnected." if done else "Could not disconnect.", "INFO" if done else "FAILURE")
        finally:
            self.running = False
            self.app.post(self.app.disconnect_finished, done)

    def _build_tasks(self, work_plan, opts):
        # An explicit task list wins outright. "Test Starred" knows exactly which route on which
        # server it wants; rebuilding that as locations x plan would test every protocol on every
        # server, which is a different (and much longer) run.
        explicit = opts.get("routes")
        if explicit is not None:
            locations = []
            tasks = []
            for r in explicit:
                # Carry the tier through: Quick Find decides which servers an account may use
                # from this flag, and dropping it here made a Free account look identical to
                # a Pro one, so the paid servers were walked anyway.
                loc = {"city": r["city"], "location": r.get("node", ""), "country": r["country"],
                       "is_free": bool(r.get("is_free"))}
                if host.loc_key(loc) not in {host.loc_key(l) for l in locations}:
                    locations.append(loc)
                tasks.append((loc, r["proto"], int(r["port"])))
            if opts.get("chaos_mode"):
                host.random.shuffle(tasks)
            return locations, tasks

        keys = opts["keys"]
        # An empty key set has always meant "every server". The app now sends an explicit, possibly
        # empty, set once the sidebar filters are applied (scoped=True): empty then means NO server,
        # and must not fall back to a full sweep.
        everything = not keys and not opts.get("scoped")
        locations = [l for l in host.LocationManager.load_locations() if everything or host.loc_key(l) in keys]
        if opts["random_cities"]:
            host.random.shuffle(locations)
        tasks = [(loc, proto, port) for loc in locations for proto, ports in work_plan.items() for port in ports]
        if opts["chaos_mode"]:
            host.random.shuffle(tasks)
        return locations, tasks

    def _run(self, work_plan, opts):
        kept_connection = None
        ok = fail = executed = 0
        stuck_recoveries = 0
        net_mod = getattr(host, "_net", None)
        quality_gate_active = bool(opts.get("quality_check"))
        slow_rejects = 0
        try:
            locations, tasks = self._build_tasks(work_plan, opts)
            if not locations:
                self.log(f"No locations match the selection (or locations.json is missing at {host.LOCATIONS_FILE})",
                         "FAILURE")
                return

            total = len(tasks)
            self.log(f"Queued {len(locations)} locations, {total} tests", "HEADER")

            # Quick Find asks the client which servers this account may use. The marker is
            # account-relative ("you cannot use this"), so it answers the question directly and the
            # 25-free-then-paid walk never happens on a Pro account. Runs here, on the worker thread;
            # run_cli can block, and blocking the UI thread for it would freeze the window.
            skip_paid = False
            # Scope sweeps and Quick Find both test "whatever this account can reach", so both ask
            # the client once. An explicit route list (Test Starred, a selected-row run) is left
            # alone: the user named those routes and means them.
            if opts.get("quick_find") or opts.get("routes") is None:
                try:
                    code, out = self.run_cli(["locations"], timeout=5)
                except Exception:
                    code, out = -1, ""
                free_account = host.diag.detect_free_account_from_locations_cli(out if code == 0 else "")
                if free_account is True:
                    skip_paid = True
                    self.log("Free Windscribe account detected; testing free servers only.", "WARN")
                elif free_account is False:
                    self.log("Windscribe Pro account detected; testing all regions.", "INFO")

            probe_candidates = opts.get("probe_candidates") or []
            if probe_candidates:
                combos = [(p, int(port)) for _l, p, port in tasks]
                batches = [[(cand, proto, port) for proto, port in combos] for cand in probe_candidates]
            else:
                batches = [tasks]

            for b_idx, batch_tasks in enumerate(batches):
                is_probe = bool(probe_candidates)
                if skip_paid:
                    # Drop paid nodes for this batch and for the run: a Free account cannot use them,
                    # so walking them burns a timeout each just to record INVALID_LOC.
                    kept = [t for t in batch_tasks if t[0].get("is_free")]
                    if kept:
                        batch_tasks = kept
                    else:
                        self.log("No free servers in this batch; using the mixed queue.", "WARN")

                has_next = is_probe and (b_idx + 1 < len(batches))
                cand_ok = 0
                cand_protos = set()      # distinct protocols that carried traffic on this server
                switched_invalid = False
                aborted = False

                # "Skip already tested" used to be applied silently inside the loop, so the header
                # said "Queued 1 locations, 36 tests" and the first visible line was [3/36] with no
                # explanation - which reads as the switch not working. Drop them here instead, and
                # say how many. Probes and Quick Find are exempt: both are asking "what works right
                # now", and their routes were picked to be tried.
                if opts.get("resume") and not is_probe and not opts.get("quick_find"):
                    before = len(batch_tasks)
                    batch_tasks = [t for t in batch_tasks
                                   if not self.db.is_tested(t[0]["location"], t[0]["city"],
                                                            t[0]["country"], t[1], t[2])]
                    skipped = before - len(batch_tasks)
                    if skipped:
                        self.log(f"Skip already tested: skipped {skipped} tested routes "
                                 f"({len(batch_tasks)} remaining).", "INFO")
                    if not batch_tasks:
                        self.log("All selected routes were already tested; nothing remaining to run.",
                                 "WARN")
                        continue

                total = len(batch_tasks)
                workers = int(opts.get("parallel_workers") or 1)
                if workers > 1 and total > 1 and not is_probe:
                    dok, dinfo = _docker_pool.docker_available()
                    if dok:
                        self.log(
                            f"Running {total} tests concurrently across {workers} Docker workers ({dinfo})...",
                            "INFO",
                        )
                        pool = _docker_pool.ParallelDockerPool(self.app, self.db, workers=workers)
                        self._docker_pool = pool
                        try:
                            summary = pool.run(batch_tasks, opts)
                        finally:
                            if self._docker_pool is pool:
                                self._docker_pool = None
                        ok += summary.get("ok", 0)
                        fail += summary.get("fail", 0)
                        break
                    self.log(f"Docker parallel mode unavailable ({dinfo}); using sequential mode.", "WARN")

                # Whether this batch can be filtered at all. If the up-front account check failed and
                # the first INVALID_LOC flips skip_paid mid-batch, the remaining paid nodes in THIS
                # batch must still be skipped - but only when there is something left to run.
                has_free_in_batch = any(t[0].get("is_free") for t in batch_tasks)
                batch_skipped_paid = 0
                if b_idx > 0 and batch_tasks:
                    cand = batch_tasks[0][0]
                    self.log(f"Smart Probe: trying fallback server {cand['city']} ({cand['country']})", "HEADER")

                for i, (loc, proto, port) in enumerate(batch_tasks, 1):
                    if self.stop_event.is_set():
                        break

                    # skip_paid can be flipped by the INVALID_LOC branch below, long after this
                    # batch was built. Without this, the rest of a mixed batch marched on into
                    # servers a Free account cannot use, one timeout each.
                    if skip_paid and not loc.get("is_free") and has_free_in_batch:
                        batch_skipped_paid += 1
                        continue

                    city, node, country = loc["city"], loc["location"], loc["country"]
                    route = f"{proto}:{port}"

                    # Kept as the belt to the filter's braces above: the database can gain a
                    # result while a long run is in progress.
                    if opts["resume"] and self.db.is_tested(node, city, country, proto, port):
                        continue

                    executed += 1
                    self.app.post(self.app.begin_test, i, total, executed, city, node, country, route)
                    self.log(f"[{i}/{total}] {city} ({country}) via {route}", "HEADER")

                    self.phase(self.DISCONNECT, "active")
                    t0 = host.time.time()
                    if not self.ensure_disconnected():
                        self.phase(self.DISCONNECT, "fail")
                        recovered = False
                        if self.engine_is_hung() and stuck_recoveries < host.MAX_STUCK_RECOVERIES:
                            # Same dead end as the Error-6 text, same cure. This is the only other place
                            # allowed to restart, so the cap still holds.
                            stuck_recoveries += 1
                            recovered = self.recover_engine()
                            if recovered:
                                self.log("Windscribe stopped answering; restarted it.", "WARN")
                                # Same readiness rule as the Error-6 path: a restarted client answers
                                # "Disconnected" while it still drops connect requests.
                                if not self.wait_until_accepts_connect(host.connect_target(loc), route):
                                    if self.stop_event.is_set():
                                        break
                                    self.log("Windscribe restarted but would not accept a connection; "
                                             "recording this route and moving on.", "FAILURE")
                                    self.db.record_result(node, city, country, proto, port, "CLI_STUCK", 0,
                                                          None, None, opts["profile_name"])
                                    self.app.post(self.app.add_result_row, city, node, country, proto, port,
                                                  "CLI_STUCK", 0, None, None)
                                    fail += 1
                                    continue
                        if not recovered:
                            if self.stop_event.is_set():
                                break
                            if self.engine_is_hung():
                                # The client is gone and cannot be brought back: every remaining route
                                # would wait out a timeout and record nothing. Stop, like the Error-6 path.
                                self.log(f"Windscribe stopped answering and could not be restarted "
                                         f"({stuck_recoveries}/{host.MAX_STUCK_RECOVERIES} restarts used). "
                                         f"Close Windscribe, open it again, then restart the run.", "FAILURE")
                                aborted = True
                                break
                            self.log("Could not disconnect, skipping this test.", "FAILURE")
                            continue
                    self.phase(self.DISCONNECT, "done", host.time.time() - t0)
                    if self.stop_event.is_set():
                        break

                    self.phase(self.CONNECT, "active")
                    start_ts = self.now()
                    target = host.connect_target(loc)
                    client_log_off = host.diag.client_log_offset()
                    self.run_cli(["connect", "-n", target, route], timeout=opts["timeout"] + 15)
                    self.stop_event.wait(1)

                    _, status_out = self.run_cli(["status"])
                    if "Location does not exist" in status_out or "is disabled" in status_out:
                        self.phase(self.CONNECT, "fail")
                        self.log(f"{city} is unavailable, skipping.", "FAILURE")
                        self.db.record_result(node, city, country, proto, port, "INVALID_LOC", 0, None, None,
                                              opts["profile_name"])
                        self.app.post(self.app.add_result_row, city, node, country, proto, port,
                                      "INVALID_LOC", 0, None, None)
                        fail += 1
                        # The client refused a paid node, which only a Free account does. The
                        # up-front check may have timed out; this evidence needs no extra call, so
                        # act on it and stop burning a timeout per paid server.
                        if (not loc.get("is_free") and not skip_paid
                                and (opts.get("quick_find") or opts.get("routes") is None)):
                            skip_paid = True
                            self.log("Skipping paid-only servers for this free account.", "WARN")

                        if is_probe and has_next:
                            switched_invalid = True
                            self.log(f"Smart Probe: {city} is unavailable on this account; switching server.", "WARN")
                            break
                        continue

                    connected, duration = self.wait_for_connection(start_ts, opts["timeout"])

                    # The VPN engine can die (an Error 6 abort leaves the client unable to answer for
                    # good). Restart it and retry this route once. If it dies again on the retry, record
                    # the route and move on: Error 6 strikes individual Stealth/WStunnel attempts, so
                    # aborting the whole queue for one bad route is what threw away the rest of a run.
                    _, after = self.run_cli(["status"])
                    if self.engine_is_dead(after):
                        self.phase(self.CONNECT, "fail")
                        restarted = False
                        if stuck_recoveries < host.MAX_STUCK_RECOVERIES:
                            stuck_recoveries += 1
                            restarted = self.recover_engine()
                        if restarted:
                            self.phase(self.CONNECT, "active")
                            # A restart that answers "Disconnected" is not ready: the client still drops
                            # connect requests for a few seconds. Without this wait the route below burned
                            # a full timeout and was recorded as a failure while the client was fine.
                            if not self.wait_until_accepts_connect(target, route):
                                if self.stop_event.is_set():
                                    # Stop is not a verdict about the route: record nothing and leave.
                                    self.log("Stopped during recovery; this test was not recorded.", "WARN")
                                    aborted = True
                                    break
                                self.log("Windscribe restarted but would not accept a connection; "
                                         "recording this route and moving on.", "FAILURE")
                                self.db.record_result(node, city, country, proto, port, "CLI_STUCK", 0,
                                                      None, None, opts["profile_name"])
                                self.app.post(self.app.add_result_row, city, node, country, proto, port,
                                              "CLI_STUCK", 0, None, None)
                                fail += 1
                                continue
                            self.log("Retrying this route after the restart.", "WARN")
                            start_ts = self.now()
                            self.run_cli(["connect", "-n", target, route], timeout=opts["timeout"] + 15)
                            self.stop_event.wait(1)
                            connected, duration = self.wait_for_connection(start_ts, opts["timeout"])
                            _, after = self.run_cli(["status"])
                            if self.engine_is_dead(after):
                                # The restart worked, so the client is fine; this ROUTE is what keeps
                                # killing it. Record the route and carry on with the queue.
                                self.log("Windscribe broke again; recording this route and moving on.",
                                         "FAILURE")
                                self.db.record_result(node, city, country, proto, port, "CLI_STUCK", 0,
                                                      None, None, opts["profile_name"])
                                self.app.post(self.app.add_result_row, city, node, country, proto, port,
                                              "CLI_STUCK", 0, None, None)
                                fail += 1
                                continue
                        else:
                            # No restart left. This is the opposite case from above: the CLIENT is what
                            # is broken, so every remaining route would fail the same way. Stop.
                            if self.stop_event.is_set():
                                # The user pressed Stop while recovery was waiting. That is not a verdict
                                # about the route, so record nothing and leave cleanly.
                                self.log("Stopped during recovery; this test was not recorded.", "WARN")
                                aborted = True
                                break
                            self.log(f"Windscribe's VPN engine stopped responding and could not be "
                                     f"restarted ({stuck_recoveries}/{host.MAX_STUCK_RECOVERIES} restarts "
                                     f"used). Close Windscribe, open it again, then restart the run.",
                                     "FAILURE")
                            self.db.record_result(node, city, country, proto, port, "CLI_STUCK", 0,
                                                  None, None, opts["profile_name"])
                            self.app.post(self.app.add_result_row, city, node, country, proto, port,
                                          "CLI_STUCK", 0, None, None)
                            fail += 1
                            aborted = True
                            break

                    # User pressed Stop while we were still connecting: undo and leave, don't record a bogus failure.
                    if self.stop_event.is_set() and not connected:
                        self.run_cli(["disconnect"])
                        self.log("Stopped while connecting; this test was not recorded.", "WARN")
                        aborted = True
                        break

                    ping_avg = loss = None
                    speed_mbps = None
                    quality_ok = True
                    carried = False
                    status_str = "FAILURE"
                    err = ""
                    reason = ""
                    if connected:
                        self.phase(self.CONNECT, "done", duration)
                        # Name the city: without it the log line cannot be tied to a route, and a
                        # reader (or a parser) sees "Connected in 12.2s" with no idea what connected.
                        self.log(f"Connected to {host.loc_name(city, node)} via {route} in {duration:.2f}s",
                                 "SUCCESS")

                        carried, result, err = self.settle_and_ping(
                            opts["ping_host"], opts["ping_count"], opts["settle"],
                            host.cli_server_name(city, node))
                        ping_avg, loss = ((result["avg"], result["loss"])
                                          if isinstance(result, dict) else (None, None))

                        # "Connected" with no packet coming back is the flapping case: Windscribe shows the
                        # tunnel up while the handshake keeps dying. Only a real reply counts as a working route.
                        if carried:
                            status_str = "SUCCESS"
                            ok += 1
                            cand_ok += 1
                            cand_protos.add(proto)
                            if (
                                opts.get("quality_check")
                                and host.diag.route_health(loss) <= 1
                                and net_mod is not None
                                and hasattr(net_mod, "measure_tunnel_quality")
                            ):
                                self.phase(self.SPEED, "active")
                                try:
                                    q = net_mod.measure_tunnel_quality()
                                except Exception:
                                    q = None
                                if isinstance(q, dict):
                                    speed_mbps = q.get("mbps")
                                    ttfb_ms = q.get("ttfb_ms")
                                    min_mbps = float(opts.get("min_speed_mbps", 0.5))
                                    if not q.get("ok") or (speed_mbps is not None and speed_mbps < min_mbps):
                                        detail = (f"{speed_mbps:.2f} Mbps < {min_mbps} Mbps"
                                                  if speed_mbps is not None else (q.get("error") or "no HTTPS"))
                                        bar_txt = (f"{speed_mbps:.1f} {host.t('mbps')}"
                                                   if speed_mbps is not None else host.t("no_https"))
                                        self.phase(self.SPEED, "fail", None, bar_txt)
                                        if opts.get("stop_on_success") and quality_gate_active:
                                            quality_ok = False
                                            reason = "quality_slow"
                                            slow_rejects += 1
                                            self.log(f"Route {route} failed quality check ({detail}); "
                                                     f"keeping search going.", "WARN")
                                            if getattr(self.app, "toast", None):
                                                self.app.post(self.app.toast,
                                                              host.t("quality_rejected_toast", route=route, detail=detail),
                                                              "warn", ms=4200)
                                            if slow_rejects >= 3 and q.get("ok"):
                                                quality_gate_active = False
                                                self.log("Quality speed gate paused for this run (slow base ISP).", "WARN")
                                        else:
                                            self.log(f"Quality check: slow ({detail})", "WARN")
                                    elif speed_mbps is not None:
                                        self.phase(self.SPEED, "done", None, f"{speed_mbps:.1f} {host.t('mbps')}")
                                        self.log(f"Quality check: {speed_mbps:.2f} Mbps "
                                                 f"(TTFB {ttfb_ms:.0f} ms)", "INFO")
                                    else:
                                        self.phase(self.SPEED, "done", None, "HTTPS OK")
                                        self.log(f"Quality check: HTTPS reachable (TTFB {(ttfb_ms or 0.0):.0f} ms)",
                                                 "INFO")
                                else:
                                    self.phase(self.SPEED, "fail", None, host.t("no_https"))
                            else:
                                self.phase(self.SPEED, "skip")
                        else:
                            fail += 1
                            # The client said Connected and then the tunnel died. Recording this as
                            # FAILURE put it in the Results table as "Timed out", which is wrong and
                            # hid the fact that 140 routes did connect on this network.
                            status_str = "DROPPED"
                            reason = host.diag.classify_failure(
                                host.diag.read_client_log_since(client_log_off), status_str, err or "")
                            self.log(f"Connected but the tunnel dropped: {err}"
                                     f"{host.failure_suffix(reason)}", "FAILURE")
                    else:
                        fail += 1
                        self.phase(self.CONNECT, "fail", opts["timeout"])
                        reason = host.diag.classify_failure(
                            host.diag.read_client_log_since(client_log_off), status_str, err or "")
                        self.log(f"Timed out on {route}{host.failure_suffix(reason)}", "FAILURE")

                    try:
                        self.db.record_result(node, city, country, proto, port, status_str, duration,
                                              ping_avg, loss, opts["profile_name"], reason=reason,
                                              speed_mbps=speed_mbps)
                    except TypeError:
                        try:
                            self.db.record_result(node, city, country, proto, port, status_str, duration,
                                                  ping_avg, loss, opts["profile_name"], reason=reason)
                        except TypeError:
                            self.db.record_result(node, city, country, proto, port, status_str, duration,
                                                  ping_avg, loss, opts["profile_name"])
                    self.app.post(self.app.add_result_row, city, node, country, proto, port, status_str,
                                  duration, ping_avg, loss)
                    if reason and getattr(self.app, "set_result_reason", None):
                        self.app.post(self.app.set_result_reason, city, node, country, proto, port, reason)
                    if speed_mbps is not None and getattr(self.app, "set_result_speed", None):
                        self.app.post(self.app.set_result_speed, city, node, country, proto, port, speed_mbps)

                    if carried:
                        # An explicit Stop on a working tunnel means "keep this one", not "throw it
                        # away and leave me disconnected": the user waited for it to come up.
                        if self.stop_event.is_set():
                            kept_connection = f"{host.loc_name(city, node)} · {route}"
                            self.log(f"Stopped while connected; staying on {kept_connection}.",
                                     "SUCCESS")
                            aborted = True
                            break
                        if opts["stop_on_success"]:
                            # A tunnel that drops 40-80% of its packets is not a working connection,
                            # it is a connection that answers sometimes. Automatic latching still
                            # enforces that, even though a manual Stop does not.
                            loss_ok = host.diag.route_health(loss) <= 1
                            if not loss_ok:
                                self.log(f"Route {route} had {loss:.0f}% packet loss (>35%); "
                                         f"keeping search going.", "WARN")
                            elif not quality_ok:
                                pass
                            else:
                                kept_connection = f"{host.loc_name(city, node)} · {route}"
                                self.log(f"Stop on success: staying connected to {kept_connection}.",
                                         "SUCCESS")
                                aborted = True
                                break

                    self.run_cli(["disconnect"])
                    self.stop_event.wait(2)

                self.report_paid_skips(batch_skipped_paid)

                if self.stop_event.is_set() or aborted or kept_connection:
                    break
                if not is_probe or cand_ok > 0:
                    break            # this candidate gave us something; stop walking servers
                if has_next and not switched_invalid and batch_tasks:
                    self.log(f"Smart Probe: 0 working routes on {batch_tasks[0][0]['city']}; "
                             f"retrying on another server.", "WARN")

        except Exception as e:
            self.log(f"Critical Error: {e}", "FAILURE")
        finally:
            self.running = False
            self.app.post(self.app.job_finished, kept_connection, ok, fail)


