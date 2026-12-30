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

"""Unit tests for how the coordinator in pipeline.py plans a job.

Google Cloud clients, state, and the use case are replaced with fakes.
"""

import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from test_dead_letter import load_pipeline  # noqa: E402

ATTRS = {"eventType": "OBJECT_FINALIZE", "bucketId": "inbox", "objectId": "set.zip",
         "objectGeneration": "1"}


class CoordinatorTest(unittest.TestCase):
    def setUp(self):
        self.pipeline = load_pipeline()
        self.pipeline.gcs = mock.MagicMock()
        self.pipeline.MAX_TASKS = 2
        self.pipeline._store_inputs = lambda job_id, inputs: list(inputs)
        self.state = self.pipeline.state = mock.Mock()
        self.state.get_job.return_value = None
        self.state.list_tasks.return_value = []
        self.pipeline.model_armor.enabled = lambda: False
        self.pipeline.model_armor.is_block_error = lambda exc: False
        self.use_case = self.pipeline.use_case
        self.use_case.SUPPORTED_TYPES = {".zip": "application/zip"}
        self.use_case.plan = mock.Mock()

    def test_tasks_over_the_limit_are_counted_as_omitted(self):
        for planned, kept, omitted in ((2, 2, 0), (5, 2, 3)):
            self.state.create_job.reset_mock()
            self.use_case.plan.return_value = [{"n": i} for i in range(planned)]
            with self.assertLogs(self.pipeline.log) as logs:
                self.pipeline.coordinator(b"", ATTRS)
            self.assertEqual(any("extra tasks dropped" in m for m in logs.output), omitted > 0)
            args, kwargs = self.state.create_job.call_args
            self.assertEqual(len(args[-1]), kept)
            self.assertEqual(kwargs, {"omitted": omitted})

    def test_rejected_upload_fails_the_job_without_a_retry(self):
        error = self.pipeline.common.RejectedUploadError("too large")
        screen = mock.Mock(side_effect=error)
        self.use_case.plan.side_effect = error
        for armor in (False, True):  # with Model Armor, screening unpacks the upload first
            self.state.reset_mock()
            self.pipeline.model_armor.enabled = lambda armor=armor: armor
            self.use_case.screening_documents = screen
            with self.assertLogs(self.pipeline.log, level="ERROR"):
                self.pipeline.coordinator(b"", ATTRS)  # returns, so the message is acknowledged
            self.assertEqual(self.state.create_failed_job.call_args.args[-1], "too large")
            self.state.create_job.assert_not_called()

    def test_closed_job_is_not_planned_again(self):
        for status in ("blocked", "failed"):
            self.state.get_job.return_value = {"status": status}
            self.pipeline.coordinator(b"", ATTRS)
        self.use_case.plan.assert_not_called()


if __name__ == "__main__":
    unittest.main()
