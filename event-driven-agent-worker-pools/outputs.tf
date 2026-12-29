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

output "inbox_bucket" {
  description = "Upload documents here to start a job (accepts .zip, .md, .txt)."
  value       = google_storage_bucket.bucket["inbox"].name
}

output "outbox_bucket" {
  description = "Assembled results are written here."
  value       = google_storage_bucket.bucket["outbox"].name
}

output "dashboard_url" {
  description = "Cloud Monitoring dashboard: backlog, instances, scaling, pipeline events, and logs."
  value       = "https://console.cloud.google.com/monitoring/dashboards/custom/${element(split("/", google_monitoring_dashboard.agents.id), 3)}?project=${var.project_id}"
}

output "firestore_url" {
  description = "Jobs and tasks in the Firestore console."
  value       = "https://console.cloud.google.com/firestore/databases/${google_firestore_database.state.name}/data/panel/jobs?project=${var.project_id}"
}

output "logs_url" {
  description = "Agent pipeline logs in Logs Explorer."
  value       = "https://console.cloud.google.com/logs/query;query=${urlencode(local.pipeline_logs)}?project=${var.project_id}"
}

output "traces_url" {
  description = "Trace Explorer: one trace per task, with ADK agent, Gemini, and tool spans (enable_tracing = true)."
  value       = "https://console.cloud.google.com/traces/explorer?project=${var.project_id}"
}
