"""Regression tests for relay shutdown; GStreamer is mocked, no networking."""
import contextlib
import io
import signal
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from destination_worker import run_pipeline

GST=SimpleNamespace(State=SimpleNamespace(PLAYING="PLAYING",NULL="NULL"),
                    StateChangeReturn=SimpleNamespace(SUCCESS="SUCCESS",FAILURE="FAILURE"),
                    MessageType=SimpleNamespace(ERROR=1,EOS=2),SECOND=1000000000)
GIO=SimpleNamespace(TlsCertificateFlags=SimpleNamespace(VALIDATE_ALL=127))


class RelayLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.stderr=io.StringIO()
        self.stdout=io.StringIO()
        self.pipeline=Mock()
        self.src=Mock()
        self.output=Mock()
        self.pipeline.get_by_name.side_effect={"src":self.src,"output":self.output}.__getitem__
        self.bus=self.pipeline.get_bus.return_value
        self.output.get_property.return_value=None
        self.states=[]
        self.play_result="SUCCESS"
        self.cleanup_result="SUCCESS"
        self.before_cleanup=None
        self.pipeline.set_state.side_effect=self.set_state

    def set_state(self,state):
        self.states.append(state)
        if state=="NULL":
            # Failure must already be visible before GStreamer is torn down.
            self.before_cleanup=self.stderr.getvalue()
            return self.cleanup_result
        return self.play_result

    def invoke(self,check_only=False):
        previous=signal.getsignal(signal.SIGTERM)
        try:
            with contextlib.redirect_stdout(self.stdout),contextlib.redirect_stderr(self.stderr):
                run_pipeline(GST,GIO,self.pipeline,6,"volleyball6-h264",
                             "rtmps://example.invalid/live/private-key","source",check_only)
        finally:
            self.assertEqual(signal.getsignal(signal.SIGTERM),previous)

    def assert_failure(self,reason):
        with self.assertRaises(SystemExit) as exc:
            self.invoke()
        self.assertEqual(exc.exception.code,1)
        self.assertEqual(self.states,["PLAYING","NULL"])
        self.assertIn(reason,self.before_cleanup)
        self.assertNotIn("private-key",self.stderr.getvalue())
        self.assertIn("Relay pipeline set to NULL",self.stdout.getvalue())

    def test_error_category_logged_before_null(self):
        child,parent=Mock(),Mock()
        child.get_name.return_value="rtmp-child"
        child.get_parent.return_value=parent
        parent.get_name.return_value="output"
        self.bus.timed_pop_filtered.return_value=SimpleNamespace(type=1,src=child)
        self.assert_failure("GStreamer pipeline error: output")

    def test_eos_logged_before_null(self):
        self.bus.timed_pop_filtered.return_value=SimpleNamespace(type=2)
        self.assert_failure("Unexpected EOS")

    def test_progress_timeout_logged_before_null(self):
        self.bus.timed_pop_filtered.return_value=None
        with patch("destination_worker.time.monotonic",side_effect=[100,131]):
            self.assert_failure("RTMP send-progress timeout")

    def test_start_failure_logged_before_null(self):
        self.play_result="FAILURE"
        self.assert_failure("Pipeline startup failed")

    def test_exception_redacted_before_null(self):
        self.bus.timed_pop_filtered.side_effect=RuntimeError("private-key")
        self.assert_failure("Relay failure: RuntimeError")

    def test_sigterm_requests_clean_stop(self):
        def receive_signal(*args):
            signal.getsignal(signal.SIGTERM)(signal.SIGTERM,None)
            return None
        self.bus.timed_pop_filtered.side_effect=receive_signal
        self.invoke()
        self.assertEqual(self.states,["PLAYING","NULL"])
        self.assertEqual(self.stderr.getvalue(),"")
        self.assertIn("Relay pipeline set to NULL",self.stdout.getvalue())

    def test_check_does_not_play_but_cleans_up(self):
        self.invoke(check_only=True)
        self.assertEqual(self.states,["NULL"])
        self.bus.timed_pop_filtered.assert_not_called()

    def test_cleanup_failure_does_not_hide_original_event(self):
        self.cleanup_result="FAILURE"
        self.bus.timed_pop_filtered.return_value=SimpleNamespace(type=2)
        with self.assertRaises(SystemExit) as exc:
            self.invoke()
        self.assertEqual(exc.exception.code,1)
        self.assertIn("Unexpected EOS",self.before_cleanup)
        self.assertIn("Relay cleanup failed",self.stderr.getvalue())
        self.assertNotIn("Relay pipeline set to NULL",self.stdout.getvalue())
