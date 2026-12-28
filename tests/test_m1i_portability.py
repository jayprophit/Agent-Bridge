"""M1I focused portability regressions (Batch A product-defect corrections).

Each class pins one M1H root cause and the honest behaviour required on every
supported platform (Linux, Windows, macOS). No network, no external tools
beyond the local openssl CLI used by the existing node-transport fixture and
no production-side test hooks.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock


class HardwareProfilerPortabilityTests(unittest.TestCase):
    """M1H R9: optional psutil CPU-frequency probing degrades honestly."""

    def _profile(self, fake_psutil):
        from device.hardware_profiler import HardwareProfiler
        with mock.patch.dict(sys.modules, {"psutil": fake_psutil}):
            return HardwareProfiler().profile_cpu(force_refresh=True)

    def test_missing_cpu_freq_attribute_degrades_to_unknown(self):
        fake = types.SimpleNamespace(cpu_count=lambda logical=True: 4)
        info = self._profile(fake)
        self.assertEqual(info.frequency_mhz, 0)
        self.assertEqual(info.logical_cores, 4)
        self.assertEqual(info.physical_cores, 4)

    def test_cpu_freq_failure_degrades_to_unknown(self):
        def boom():
            raise RuntimeError("denied by host")

        fake = types.SimpleNamespace(cpu_count=lambda logical=True: 2,
                                     cpu_freq=boom)
        info = self._profile(fake)
        self.assertEqual(info.frequency_mhz, 0)
        self.assertEqual(info.logical_cores, 2)

    def test_available_cpu_freq_is_recorded(self):
        fake = types.SimpleNamespace(
            cpu_count=lambda logical=True: 8,
            cpu_freq=lambda: types.SimpleNamespace(max=3600.0))
        info = self._profile(fake)
        self.assertEqual(info.frequency_mhz, 3600)

    def test_psutil_absent_uses_platform_cpu_count_only(self):
        info = self._profile(None)  # `import psutil` raises ImportError
        self.assertEqual(info.frequency_mhz, 0)
        self.assertEqual(info.logical_cores, os.cpu_count() or 0)


class ProgressNormalizationPortabilityTests(unittest.TestCase):
    """M1H R6: error signatures normalize path separators host-independently."""

    def test_windows_paths_equal_across_drives(self):
        from progress import normalize_error
        a = normalize_error(
            'File "C:\\w\\a.py", line 42, in <module>\nValueError: bad 12345')
        b = normalize_error(
            'File "D:\\o\\a.py", line 1042, in <module>\nValueError: bad 7')
        self.assertEqual(a, b)
        self.assertEqual(a, "ValueError: bad N @ a.py")

    def test_unc_path_keeps_only_filename(self):
        from progress import normalize_error
        sig = normalize_error(
            'File "\\\\fileserver\\share\\private-dir\\mod.py", line 7, in x\n'
            'RuntimeError: boom')
        self.assertTrue(sig.endswith("@ mod.py"), sig)
        for leaked in ("fileserver", "share", "private-dir"):
            self.assertNotIn(leaked, sig)

    def test_mixed_separators_and_user_directories_not_retained(self):
        from progress import normalize_error
        sig = normalize_error(
            'File "C:/Users/alice.secret/private\\proj/app.py", line 3, in f\n'
            'KeyError: nope')
        self.assertTrue(sig.endswith("@ app.py"), sig)
        for leaked in ("alice", "private", "Users", "C:"):
            self.assertNotIn(leaked, sig)

    def test_posix_path_keeps_only_filename(self):
        from progress import normalize_error
        sig = normalize_error(
            'File "/home/alice/secret/a.py", line 9, in <module>\n'
            'ValueError: oops')
        self.assertTrue(sig.endswith("@ a.py"), sig)
        self.assertNotIn("alice", sig)
        self.assertNotIn("secret", sig)

    def test_malformed_inputs_do_not_crash_or_leak_directories(self):
        from progress import normalize_error
        for text in ("", 'File ""', 'File "/"', 'File "\\\\"', 'File "C:\\\\"',
                     'File "C:\\\\dir\\\\"', 'File ".."', 'File "."',
                     'File "C:dir"', "x" * 500,
                     'File "C:file.py"\nNameError: y'):
            sig = normalize_error(text)
            self.assertIsInstance(sig, str)
            self.assertLessEqual(len(sig), 200)
            self.assertNotIn("C:\\dir", sig)

    def test_drive_relative_path_keeps_filename(self):
        from progress import normalize_error
        sig = normalize_error('File "C:file.py", line 1, in x\nNameError: y')
        self.assertTrue(sig.endswith("@ file.py"), sig)

    def test_error_category_and_exit_code_retained(self):
        from progress import normalize_error
        sig = normalize_error(
            'File "C:\\w\\a.py", line 1\nOSError: down\nexit code 2')
        self.assertTrue(sig.startswith("OSError:"))
        self.assertIn("[2]", sig)
        self.assertIn("@ a.py", sig)


class SysinfoPortabilityTests(unittest.TestCase):
    """M1H R5: machine roots are reported honestly on POSIX and Windows."""

    def test_inventory_reports_roots_without_leaking_home(self):
        import sysinfo
        inv = sysinfo.inventory()
        self.assertTrue(inv["drives"])
        if os.name == "nt":
            self.assertTrue(all(inv["drives"]))
        else:
            self.assertEqual(inv["drives"], ["/"])
            self.assertNotIn(str(Path.home()), inv["drives"])
        self.assertIn(inv["admin"], ("ADMIN_ACTIVE", "ADMIN_NOT_ACTIVE",
                                     "ADMIN_UNKNOWN"))
        blob = json.dumps(inv)
        self.assertIsNone(re.search(r"(?i)(api[_-]?key|password|passwd)\s*[:=]", blob))
        self.assertNotIn("PRIVATE KEY", blob)


class _DurationServer:
    def __init__(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        class H(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                body = b"ok" if self.path == "/" else b"nope"
                code = 200 if self.path == "/" else 404
                self.send_response(code)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        self.port = self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base(self):
        return f"http://127.0.0.1:{self.port}"

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.thread.join(timeout=5)


class NetDurationPrecisionTests(unittest.TestCase):
    """M1H R10: measured duration_s stays strictly positive (never rounded)."""

    @classmethod
    def setUpClass(cls):
        cls.http = _DurationServer()

    @classmethod
    def tearDownClass(cls):
        cls.http.close()

    def test_local_loopback_durations_always_positive(self):
        import net
        for _ in range(25):
            r = net.http_get(self.http.base + "/")
            self.assertTrue(r["ok"])
            self.assertGreater(r["duration_s"], 0)
            r404 = net.http_get(self.http.base + "/nope")
            self.assertFalse(r404["ok"])
            self.assertEqual(r404["status"], 404)
            self.assertGreater(r404["duration_s"], 0)

    def test_sub_millisecond_success_not_rounded_to_zero(self):
        import net
        calls = {"n": 0}

        def clock():
            calls["n"] += 1
            return 1000.0 if calls["n"] == 1 else 1000.000041

        with mock.patch("net.time.monotonic", clock):
            r = net.http_get(self.http.base + "/")
        self.assertTrue(r["ok"])
        self.assertGreater(r["duration_s"], 0)
        self.assertAlmostEqual(r["duration_s"], 0.000041, places=12)

    def test_sub_millisecond_http_error_not_rounded_to_zero(self):
        import net
        calls = {"n": 0}

        def clock():
            calls["n"] += 1
            return 1000.0 if calls["n"] == 1 else 1000.000041

        with mock.patch("net.time.monotonic", clock):
            r = net.http_get(self.http.base + "/nope")
        self.assertFalse(r["ok"])
        self.assertEqual(r["status"], 404)
        self.assertGreater(r["duration_s"], 0)
        self.assertAlmostEqual(r["duration_s"], 0.000041, places=12)

    def test_existing_limits_and_security_behaviour_unchanged(self):
        import net
        with self.assertRaises(net.NetError):
            net.http_get(self.http.base + "/", headers={"Authorization": "Bearer x"})
        with self.assertRaises(net.NetError):
            net.http_get("ftp://example.com/x")
        with self.assertRaises(net.NetError):
            net.http_get(self.http.base + "/", cancel={"flag": True})
        r = net.http_get(self.http.base + "/", max_bytes=1)
        self.assertTrue(r["truncated"])
        self.assertEqual(r["bytes"], 1)


@unittest.skipUnless(os.name != "nt",
                     "exercises POSIX child reaping / zombie lifecycle")
class ProcPosixLifecycleTests(unittest.TestCase):
    """M1H R4: spawned children are reaped and liveness is truthful on POSIX."""

    def _cmd(self, code: str) -> str:
        return f"{shlex.quote(sys.executable)} -c {shlex.quote(code)}"

    def test_killed_spawned_child_is_reaped_and_reported_exited(self):
        import proc
        s = proc.spawn(self._cmd("import time; time.sleep(60)"))
        self.assertTrue(s["ok"])
        pid = s["pid"]
        try:
            st = proc.proc_status(pid)
            self.assertTrue(st["alive"])
            self.assertEqual(st["state"], "running")
            self.assertTrue(proc.terminate(pid)["ok"])
            w = proc.wait_for(pid, timeout_s=10)
            self.assertTrue(w["exited"])
            self.assertLess(w["duration_s"], 10)
            st2 = proc.proc_status(pid)
            self.assertFalse(st2["alive"])
            self.assertEqual(st2["state"], "exited")
            with self.assertRaises(ChildProcessError):
                os.waitpid(pid, os.WNOHANG)  # already reaped: no zombie left
        finally:
            try:
                os.waitpid(pid, os.WNOHANG)
            except (ChildProcessError, OSError):
                pass

    def test_natural_exit_is_observed_and_reaped(self):
        import proc
        s = proc.spawn(self._cmd("pass"))
        pid = s["pid"]
        deadline = time.monotonic() + 10
        seen = []
        while time.monotonic() < deadline:
            st = proc.proc_status(pid)
            if st.get("state"):
                seen.append(st["state"])
            if not st["alive"]:
                break
            time.sleep(0.02)
        self.assertFalse(proc.proc_status(pid)["alive"])
        self.assertTrue(set(seen) <= {"running", "exited_unreaped", "exited"},
                        seen)
        w = proc.wait_for(pid, timeout_s=5)
        self.assertTrue(w["exited"])
        with self.assertRaises(ChildProcessError):
            os.waitpid(pid, os.WNOHANG)

    def test_unreaped_state_is_reported_where_waitid_allows(self):
        import proc
        if not all(hasattr(os, n) for n in
                   ("waitid", "WNOWAIT", "P_PID", "WEXITED", "WNOHANG")):
            self.skipTest("waitid(WNOWAIT) unavailable on this platform")
        s = proc.spawn(self._cmd("pass"))
        pid = s["pid"]
        deadline = time.monotonic() + 10
        state = None
        while time.monotonic() < deadline:
            state = proc.proc_status(pid).get("state")
            if state == "exited_unreaped":
                break
            time.sleep(0.02)
        self.assertEqual(state, "exited_unreaped")
        self.assertFalse(proc.proc_status(pid)["alive"])
        w = proc.wait_for(pid, timeout_s=5)
        self.assertTrue(w["exited"])
        self.assertEqual(w["state"], "exited")

    def test_untracked_pids_are_never_tracked_or_reaped_by_proc(self):
        import proc
        live = os.getpid()
        self.assertNotIn(live, proc._CHILDREN)
        st = proc.proc_status(live)
        self.assertTrue(st["alive"])
        self.assertEqual(st["state"], "running")
        p = subprocess.Popen([sys.executable, "-c",
                              "import time; time.sleep(30)"])
        try:
            self.assertNotIn(p.pid, proc._CHILDREN)
            self.assertTrue(proc.proc_status(p.pid)["alive"])
        finally:
            p.kill()
            p.wait(timeout=10)


class TlsFixtureConformanceTests(unittest.TestCase):
    """M1H R11: disposable test chain carries RFC 5280 SKI/AKI extensions."""

    def _openssl_or_skip(self):
        from tests.test_node_transport import _find_openssl
        ossl = _find_openssl()
        if not ossl:
            self.skipTest("no openssl backend available")
        return ossl

    def _text(self, ossl: str, crt: str) -> str:
        r = subprocess.run([ossl, "x509", "-in", crt, "-noout", "-text"],
                           capture_output=True, text=True, timeout=60,
                           check=True)
        return r.stdout.lower()

    def test_dev_ca_and_leaf_extensions_are_conformant(self):
        from tests.test_node_transport import _make_dev_certs
        ossl = self._openssl_or_skip()
        with tempfile.TemporaryDirectory(prefix="m1i_tls_") as d:
            ca_crt, srv_crt, _srv_key = _make_dev_certs(d)
            ca_text = self._text(ossl, ca_crt)
            srv_text = self._text(ossl, srv_crt)
        self.assertIn("ca:true", ca_text)
        self.assertIn("certificate sign", ca_text)
        self.assertIn("x509v3 subject key identifier", ca_text)
        self.assertIn("x509v3 authority key identifier", ca_text)
        self.assertIn("ca:false", srv_text)
        self.assertIn("tls web server authentication", srv_text)
        self.assertIn("dns:localhost", srv_text)
        self.assertIn("ip address:127.0.0.1", srv_text)
        self.assertIn("x509v3 subject key identifier", srv_text)
        self.assertIn("x509v3 authority key identifier", srv_text)


class RegistryPlaceholderContractTests(unittest.TestCase):
    """M1H R1 (Batch B): Windows workstation seed stays truthful per host."""

    def test_windows_seed_stores_no_personal_path(self):
        from app_registry import seed_workstation_registry
        kicad = seed_workstation_registry().get("kicad")
        self.assertIn("%LOCALAPPDATA%", kicad.executable)
        self.assertNotIn("C:/Users", kicad.executable + kicad.install_path)
        self.assertTrue(kicad.executable.endswith("kicad-cli.exe"))

    def test_expand_record_paths_uses_host_environment(self):
        from app_registry import (expand_record_paths,
                                  seed_workstation_registry)
        kicad = seed_workstation_registry().get("kicad")
        expanded = expand_record_paths(kicad).executable
        if os.name == "nt":
            # %VAR% is host-native syntax on Windows: it resolves.
            self.assertNotIn("%LOCALAPPDATA%", expanded)
        else:
            # POSIX expandvars does not expand %VAR%; never fake it.
            self.assertIn("%LOCALAPPDATA%", expanded)


if __name__ == "__main__":
    unittest.main()
