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

"""Unit tests for the pure helpers. Run from the repo root:  python3 -m unittest discover -s app/tests"""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import common  # noqa: E402


class CommonTest(unittest.TestCase):
    def test_job_id_is_deterministic(self):
        a = common.job_id("inbox", "contract.md", "123")
        self.assertEqual(a, common.job_id("inbox", "contract.md", "123"))
        self.assertNotEqual(a, common.job_id("inbox", "contract.md", "124"))
        self.assertEqual(len(a), 20)

    def test_task_id(self):
        self.assertEqual(common.task_id(7), "t007")

    def test_split_gs_uri(self):
        self.assertEqual(common.split_gs_uri("gs://kb/dir/a.md"), ("kb", "dir/a.md"))
        self.assertEqual(common.split_gs_uri("gs://kb/dir/"), ("kb", "dir/"))
        self.assertEqual(common.split_gs_uri("gs://kb"), ("kb", ""))

    def test_message_ids(self):
        self.assertEqual(common.message_ids(b'{"job_id": "j1", "task_id": "t001"}'),
                         {"job_id": "j1", "task_id": "t001"})
        for data in (b"", b"not json", b"\xff", b"5", b"null", b"[]", b'"text"', b"{}",
                     b'{"job_id": 5, "task_id": null}'):
            self.assertEqual(common.message_ids(data), {}, data)

    def test_parse_intake_storage_notification(self):
        attrs = {"eventType": "OBJECT_FINALIZE", "bucketId": "inbox", "objectId": "dir/a.zip",
                 "objectGeneration": "17"}
        self.assertEqual(common.parse_intake(b"{}", attrs), ("inbox", "dir/a.zip", "17"))

    def test_parse_intake_ignores_other_storage_events(self):
        self.assertIsNone(common.parse_intake(b"", {"eventType": "OBJECT_DELETE"}))

    def test_parse_intake_job_message(self):
        body = b'{"source_uri": "gs://inbox/dir/a.zip", "generation": 17}'
        intake = common.parse_intake(body, {})
        self.assertEqual(intake, ("inbox", "dir/a.zip", "17"))
        # Same object and generation from either format is the same job.
        self.assertEqual(common.job_id(*intake), common.job_id("inbox", "dir/a.zip", "17"))

    def test_parse_intake_rejects_unknown_messages(self):
        for data, attrs in [
            (b"", {}),
            (b"not json", {}),
            (b"[]", {}),
            (b'{"source_uri": "https://example.com/a", "generation": "1"}', {}),
            (b'{"source_uri": "gs://inbox", "generation": "1"}', {}),
            (b'{"source_uri": "gs://inbox/a.zip"}', {}),
            (b'{"source_uri": "gs://inbox/a.zip", "generation": "latest"}', {}),
            (b'{"specversion": "1.0", "type": "google.cloud.storage.object.v1.finalized"}',
             {"ce-type": "google.cloud.storage.object.v1.finalized"}),
            (b"", {"eventType": "OBJECT_FINALIZE", "bucketId": "inbox"}),
        ]:
            with self.subTest(data=data, attrs=attrs), self.assertRaises(ValueError):
                common.parse_intake(data, attrs)


if __name__ == "__main__":
    unittest.main()
