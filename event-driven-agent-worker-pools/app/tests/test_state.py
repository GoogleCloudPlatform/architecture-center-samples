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

"""Unit tests for how state.py handles Firestore errors when it creates a job.

Google Cloud modules are replaced with fakes, so the tests run without
credentials or third-party packages.
"""

import pathlib
import sys
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))


class Conflict(Exception):
    pass


class AlreadyExists(Conflict):
    pass


class Aborted(Conflict):
    """Contention. In the real library this is a Conflict too, but it must be retried."""


def load_state():
    """Imports state.py with fake Google Cloud modules."""
    google = types.ModuleType("google")
    google.cloud = types.ModuleType("google.cloud")
    google.cloud.firestore = mock.MagicMock()
    google.api_core = types.ModuleType("google.api_core")
    google.api_core.exceptions = types.SimpleNamespace(
        Conflict=Conflict, AlreadyExists=AlreadyExists, Aborted=Aborted)
    modules = {"google": google, "google.cloud": google.cloud, "google.api_core": google.api_core}
    with mock.patch.dict(sys.modules, modules):
        sys.modules.pop("state", None)
        import state
        sys.modules.pop("state")
    return state


class CreateJobTest(unittest.TestCase):
    def setUp(self):
        self.state = load_state()
        self.commit = self.state.db.batch.return_value.commit
        self.create = self.state.JOBS.document.return_value.create

    def create_job(self):
        return self.state.create_job("j1", "contract_review", "gs://inbox/a.zip", "a.zip",
                                     [{"id": "t001", "input_uri": "gs://work/j1/t001.json"}])

    def test_new_job_is_created(self):
        self.assertTrue(self.create_job())
        self.assertTrue(self.state.create_failed_job("j1", "u", "gs://inbox/a.zip", "a.zip", "r"))

    def test_existing_job_is_not_an_error(self):
        self.commit.side_effect = self.create.side_effect = AlreadyExists("j1")
        self.assertFalse(self.create_job())
        self.assertFalse(self.state.create_failed_job("j1", "u", "gs://inbox/a.zip", "a.zip", "r"))

    def test_other_errors_are_raised_so_the_message_is_retried(self):
        for error in (Aborted("contention"), RuntimeError("unavailable")):
            self.commit.side_effect = self.create.side_effect = error
            with self.assertRaises(type(error)):
                self.create_job()
            with self.assertRaises(type(error)):
                self.state.create_failed_job("j1", "u", "gs://inbox/a.zip", "a.zip", "r")


if __name__ == "__main__":
    unittest.main()
