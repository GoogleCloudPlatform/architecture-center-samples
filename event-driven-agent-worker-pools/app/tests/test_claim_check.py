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

"""Unit tests for the task input claim check in pipeline.py (inputs in the work bucket, URIs in Firestore).

Google Cloud clients are replaced with fakes. Run: python3 -m unittest discover -s app/tests
"""

import json
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from test_dead_letter import load_pipeline  # noqa: E402


class PreconditionFailed(Exception):
    pass


class FakeBlob:
    def __init__(self, store, name):
        self.store, self.name = store, name

    def upload_from_string(self, data, content_type=None, if_generation_match=None):
        if if_generation_match == 0 and self.name in self.store:
            raise PreconditionFailed(self.name)
        self.store[self.name] = data.encode() if isinstance(data, str) else data

    def download_as_bytes(self):
        return self.store[self.name]


class FakeGcs:
    def __init__(self):
        self.buckets = {}

    def bucket(self, name):
        store = self.buckets.setdefault(name, {})
        return type("Bucket", (), {"blob": lambda _self, n: FakeBlob(store, n)})()


class ClaimCheckTest(unittest.TestCase):
    def setUp(self):
        self.pipeline = load_pipeline()
        self.gcs = FakeGcs()
        self.pipeline.gcs = self.gcs
        self.pipeline.WORK_BUCKET = "work"

    def test_inputs_go_to_the_work_bucket_and_tasks_keep_only_uris(self):
        big = "x" * 2_000_000  # larger than a 1 MiB Firestore document
        tasks = self.pipeline._store_inputs("job1", [{"name": "a.md", "text": big}, {"name": "b.md"}])

        # The fake use case has no label() hook, so the label defaults to the task ID.
        self.assertEqual(tasks, [
            {"id": "t001", "input_uri": "gs://work/job1/t001.json", "label": "t001"},
            {"id": "t002", "input_uri": "gs://work/job1/t002.json", "label": "t002"},
        ])
        self.assertLess(len(json.dumps(tasks)), 200)
        self.assertEqual(self.pipeline._load_input(tasks[0]), {"name": "a.md", "text": big})

    def test_label_hook_names_each_task(self):
        self.pipeline.use_case.label = lambda task_input: task_input["name"]
        tasks = self.pipeline._store_inputs("job1", [{"name": "nda.md", "text": "..."}])
        self.assertEqual(tasks[0]["label"], "nda.md")

    def test_redelivery_keeps_the_input_written_first(self):
        self.pipeline._store_inputs("job1", [{"contract_type": "NDA"}])
        tasks = self.pipeline._store_inputs("job1", [{"contract_type": "Lease"}])
        self.assertEqual(self.pipeline._load_input(tasks[0]), {"contract_type": "NDA"})

    def test_other_upload_errors_are_raised(self):
        def fail(*args, **kwargs):
            raise RuntimeError("forbidden")
        FakeBlob.upload_from_string, original = fail, FakeBlob.upload_from_string
        try:
            with self.assertRaises(RuntimeError):
                self.pipeline._store_inputs("job1", [{}])
        finally:
            FakeBlob.upload_from_string = original

    def test_inline_input_is_still_read(self):
        self.assertEqual(self.pipeline._load_input({"input": {"name": "a.md"}}), {"name": "a.md"})


if __name__ == "__main__":
    unittest.main()
