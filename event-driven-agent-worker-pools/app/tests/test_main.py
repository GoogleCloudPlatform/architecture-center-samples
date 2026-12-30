# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Unit tests for the worker runtime in main.py.

Google Cloud clients, tracing, and the pipeline are replaced with fakes, so the
tests run without credentials or third-party packages.
"""

import concurrent.futures
import contextlib
import pathlib
import sys
import threading
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))


def load_main(role="evaluator"):
    """Imports main.py with fake Google Cloud, tracing, and pipeline modules."""
    google = types.ModuleType("google")
    google.cloud = types.ModuleType("google.cloud")
    google.cloud.pubsub_v1 = mock.MagicMock()
    tracing = types.ModuleType("tracing")
    tracing.ENABLED = False
    tracing.setup = tracing.shutdown = lambda: None
    tracing.log_fields = dict
    tracing.span = lambda name, attributes: contextlib.nullcontext()
    pipeline = types.ModuleType("pipeline")
    pipeline.HANDLERS = {role: mock.Mock()}
    pipeline.dead_letter = mock.Mock()
    modules = {"google": google, "google.cloud": google.cloud, "tracing": tracing,
               "pipeline": pipeline}
    env = {"ROLE": role, "PROJECT_ID": "p", "SUBSCRIPTION_ID": "s", "DLQ_SUBSCRIPTION_ID": "d"}
    with mock.patch.dict(sys.modules, modules), mock.patch.dict("os.environ", env), \
            mock.patch("logging.basicConfig"):
        sys.modules.pop("main", None)
        import main
        sys.modules.pop("main")
    return main


class MessageTest(unittest.TestCase):
    def test_malformed_message_does_not_end_the_stream(self):
        # An exception that escapes the callback makes the client library end the stream.
        main = load_main()
        for data in (b"5", b"null", b"[]", b"not json"):
            message = mock.Mock(data=data, attributes={}, message_id="m1", delivery_attempt=1)
            handle = mock.Mock(side_effect=TypeError("malformed"))
            with self.assertLogs("worker", level="ERROR"):
                main.make_callback("task", handle)(message)
            message.nack.assert_called_once()
            message.ack.assert_not_called()


class StreamTest(unittest.TestCase):
    def run_streams(self, act):
        """Runs wait_for_streams on two streams in a thread, after act(streams) ends one."""
        main = load_main()
        streams = [concurrent.futures.Future(), concurrent.futures.Future()]

        def stop():
            for f in streams:
                if not f.done():
                    f.set_result(True)

        stop = mock.Mock(side_effect=stop)
        out = []
        thread = threading.Thread(target=lambda: out.append(main.wait_for_streams(streams, stop)),
                                  daemon=True)
        thread.start()
        act(streams)
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive(), "the worker is still waiting")
        return out[0], stop

    def test_failure_of_either_stream_stops_the_worker(self):
        for i in (0, 1):
            with self.assertLogs("worker", level="ERROR") as logs:
                failed, stop = self.run_streams(
                    lambda s, i=i: s[i].set_exception(RuntimeError("stream lost")))
            self.assertTrue(failed)
            stop.assert_called_once()
            self.assertIn("subscription stream failed", logs.output[0])

    def test_failed_stream_is_reported_after_it_is_cancelled(self):
        # stop() cancels every stream. Like the Pub/Sub client's futures, a cancelled
        # stream returns its exception (or None) instead of raising CancelledError.
        class PullFuture(concurrent.futures.Future):
            was_cancelled = False

            def cancel(self):
                self.was_cancelled = True
                if not self.done():
                    self.set_result(True)
                return True

            def cancelled(self):
                return self.was_cancelled

        main = load_main()
        for error in (None, RuntimeError("stream lost")):
            streams = [PullFuture(), PullFuture()]

            def stop(streams=streams):
                for f in streams:
                    f.cancel()

            if error:
                streams[0].set_exception(error)
                with self.assertLogs("worker", level="ERROR"):
                    self.assertTrue(main.wait_for_streams(streams, stop))
            else:
                stop()
                self.assertFalse(main.wait_for_streams(streams, stop))

    def test_normal_shutdown_is_not_a_failure(self):
        failed, stop = self.run_streams(lambda s: [f.set_result(True) for f in s])
        self.assertFalse(failed)
        stop.assert_not_called()


if __name__ == "__main__":
    unittest.main()
