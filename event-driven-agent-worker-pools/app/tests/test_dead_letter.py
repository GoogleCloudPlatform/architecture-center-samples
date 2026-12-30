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

"""Unit tests for the dead-letter handler in pipeline.py.

Google Cloud clients and the use case are replaced with fakes, so the tests run
without credentials or third-party packages. Run: python3 -m unittest discover -s app/tests
"""

import json
import pathlib
import sys
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))


class FakeState:
    """In-memory stand-in for state.py with the same status transitions."""

    def __init__(self):
        self.jobs, self.tasks = {}, {}

    def add_job(self, job_id, n, status="in_progress"):
        self.jobs[job_id] = {"status": status, "total": n, "completed": 0, "flagged": 0,
                             "source_name": "contracts.zip"}
        for i in range(1, n + 1):
            self.tasks[(job_id, f"t{i}")] = {"status": "pending"}

    def get_job(self, job_id):
        return self.jobs.get(job_id)

    def get_task(self, job_id, tid):
        return self.tasks.get((job_id, tid))

    def list_tasks(self, job_id):
        return [{"id": t, **v} for (j, t), v in self.tasks.items() if j == job_id]

    def save_result(self, job_id, tid, result):
        task = self.tasks.get((job_id, tid))
        if not task or task["status"] != "pending":
            return False
        task.update(result=result, status="worked")
        return True

    def record_review(self, job_id, tid, review):
        job, task = self.jobs.get(job_id), self.tasks.get((job_id, tid))
        if not job or not task or task["status"] == "reviewed":
            return None
        task.update(review, status="reviewed")
        job["completed"] += 1
        job["flagged"] += 0 if review["verdict"] == "approved" else 1
        finish = job["completed"] >= job["total"] and job["status"] == "in_progress"
        if finish:
            job["status"] = "assembling"
        return finish

    def create_failed_job(self, job_id, use_case, source_uri, source_name, reason):
        self.jobs[job_id] = {"status": "failed", "failed_reason": reason, "total": 0}
        return True

    def mark_job_failed(self, job_id, reason):
        self.jobs[job_id].update(status="failed", failed_reason=reason)


def load_pipeline():
    """Imports pipeline.py with fake Google Cloud modules and a fake use case."""
    google = types.ModuleType("google")
    cloud = types.ModuleType("google.cloud")
    cloud.pubsub_v1 = mock.MagicMock()
    cloud.storage = mock.MagicMock()
    google.cloud = cloud
    api_core = types.ModuleType("google.api_core")
    api_core.exceptions = types.ModuleType("google.api_core.exceptions")
    api_core.exceptions.PreconditionFailed = type("PreconditionFailed", (Exception,), {})
    google.api_core = api_core
    fake_use_case = types.SimpleNamespace(NAME="contract_review", warmup=lambda role: None)
    usecases = types.ModuleType("usecases")
    usecases.load = lambda name: fake_use_case
    modules = {
        "google": google, "google.cloud": cloud,
        "google.api_core": api_core, "google.api_core.exceptions": api_core.exceptions,
        "google.cloud.pubsub_v1": cloud.pubsub_v1, "google.cloud.storage": cloud.storage,
        "model_armor": types.ModuleType("model_armor"),
        "state": types.ModuleType("state"),
        "usecases": usecases,
    }
    with mock.patch.dict(sys.modules, modules), \
            mock.patch.dict("os.environ", {"PROJECT_ID": "test-project"}):
        sys.modules.pop("pipeline", None)
        import pipeline  # noqa: E402
    return pipeline


class DeadLetterTest(unittest.TestCase):
    def setUp(self):
        self.pipeline = load_pipeline()
        self.state = FakeState()
        self.pipeline.state = self.state
        self.assembled = []
        self.pipeline.assemble = self.assembled.append

    def dead_letter(self, role, payload, **attrs):
        attrs = {"CloudPubSubDeadLetterSourceSubscription": f"agents-{role}",
                 "CloudPubSubDeadLetterSourceDeliveryCount": "5", **attrs}
        data = json.dumps(payload).encode() if isinstance(payload, dict) else payload
        self.pipeline.dead_letter(data, attrs)

    def test_failed_specialist_task_is_flagged_and_job_completes(self):
        self.state.add_job("j1", 2)
        self.state.save_result("j1", "t1", {"summary": "ok"})
        self.state.record_review("j1", "t1", {"verdict": "approved", "issues": []})

        self.dead_letter("specialist", {"job_id": "j1", "task_id": "t2"})

        task = self.state.get_task("j1", "t2")
        self.assertEqual(task["status"], "reviewed")
        self.assertEqual(task["verdict"], "needs_review")
        self.assertIn("specialist agent failed 5", task["result"]["failed"])
        self.assertEqual(self.state.get_job("j1")["flagged"], 1)
        self.assertEqual(self.assembled, ["j1"])

    def test_job_waits_for_other_tasks_before_assembling(self):
        self.state.add_job("j1", 3)
        self.dead_letter("specialist", {"job_id": "j1", "task_id": "t1"})
        self.assertEqual(self.state.get_job("j1")["status"], "in_progress")
        self.assertEqual(self.assembled, [])

    def test_failed_evaluator_keeps_the_specialist_result(self):
        self.state.add_job("j1", 1)
        self.state.save_result("j1", "t1", {"summary": "draft"})
        self.dead_letter("evaluator", {"job_id": "j1", "task_id": "t1"})
        task = self.state.get_task("j1", "t1")
        self.assertEqual(task["result"], {"summary": "draft"})
        self.assertEqual(task["verdict"], "needs_review")
        self.assertEqual(self.assembled, ["j1"])

    def test_duplicate_dead_letter_is_counted_once(self):
        self.state.add_job("j1", 2)
        self.dead_letter("specialist", {"job_id": "j1", "task_id": "t1"})
        self.dead_letter("specialist", {"job_id": "j1", "task_id": "t1"})
        self.assertEqual(self.state.get_job("j1")["completed"], 1)

    def test_failed_coordinator_without_job_records_a_failed_job(self):
        attrs = {"eventType": "OBJECT_FINALIZE", "bucketId": "inbox", "objectId": "a.zip",
                 "objectGeneration": "1"}
        self.dead_letter("coordinator", b"", **attrs)
        jobs = list(self.state.jobs.values())
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["status"], "failed")

    def test_failed_coordinator_job_message_records_a_failed_job(self):
        self.dead_letter("coordinator", {"source_uri": "gs://inbox/a.zip", "generation": "1"})
        job_id = self.pipeline.common.job_id("inbox", "a.zip", "1")
        self.assertEqual(self.state.get_job(job_id)["status"], "failed")

    def test_coordinator_logs_and_acks_unknown_intake_messages(self):
        # For example, a raw CloudEvent that wasn't transformed into a job message.
        with self.assertLogs("worker", level="ERROR") as logs:
            self.pipeline.coordinator(b'{"specversion": "1.0"}', {"ce-type": "x"})
        self.assertIn("rejected intake message", logs.output[0])
        self.assertEqual(self.state.jobs, {})

    def test_assembly_failure_marks_the_job_failed(self):
        self.state.add_job("j1", 1)

        def broken(job_id):
            raise RuntimeError("outbox unavailable")

        self.pipeline.assemble = broken
        with self.assertLogs("worker", level="ERROR"):
            self.dead_letter("specialist", {"job_id": "j1", "task_id": "t1"})
        self.assertEqual(self.state.get_job("j1")["status"], "failed")

    def test_malformed_dead_letter_is_logged_and_acked(self):
        # The dead-letter subscription has no dead-letter topic of its own, so raising
        # here would retry the message until its retention expires.
        for data in (b"not json", b"5", b"null", b"[]", b'{"job_id": "j1"}'):
            with self.assertLogs("worker", level="ERROR") as logs:
                self.dead_letter("specialist", data)
            self.assertIn("rejected malformed dead letter", logs.output[0])
        self.assertEqual(self.state.jobs, {})

    def test_empty_result_is_flagged_without_calling_the_evaluator_agent(self):
        for i, result in enumerate((None, {})):
            job_id = f"job{i}"
            self.state.add_job(job_id, 1)
            self.state.tasks[(job_id, "t1")].update(status="worked", result=result)
            self.pipeline.use_case.review = mock.Mock()
            self.pipeline.evaluator(json.dumps({"job_id": job_id, "task_id": "t1"}).encode(), {})
            self.pipeline.use_case.review.assert_not_called()
            self.assertEqual(self.state.get_task(job_id, "t1")["verdict"], "needs_review")

    def test_unknown_source_is_ignored(self):
        with self.assertLogs("worker", level="WARNING"):
            self.dead_letter("other", {"job_id": "j1", "task_id": "t1"})
        self.assertEqual(self.state.jobs, {})


if __name__ == "__main__":
    unittest.main()
