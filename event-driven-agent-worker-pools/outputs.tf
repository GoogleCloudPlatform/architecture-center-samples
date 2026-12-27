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

locals {
  sample_file = "samples/contract_review/cymbal-robotics-contracts.zip"
  sample_ext  = ".zip"
}

output "inbox_bucket" {
  description = "Upload documents here to start a job (accepts .zip, .md, .txt)."
  value       = google_storage_bucket.bucket["inbox"].name
}

output "outbox_bucket" {
  description = "Assembled results are written here."
  value       = google_storage_bucket.bucket["outbox"].name
}

output "work_bucket" {
  description = "Per-task inputs stored here (claim-check pattern; Firestore stores only URIs)."
  value       = google_storage_bucket.bucket["work"].name
}

output "project_id" {
  description = "Project ID."
  value       = var.project_id
}

output "worker_pool_region" {
  description = "Region of the worker pools and CREMA."
  value       = local.wp_region
}

output "worker_pools" {
  description = "Agent worker pools."
  value       = { for k, wp in google_cloud_run_v2_worker_pool.agent : k => wp.name }
}

output "subscriptions" {
  description = "Agent subscriptions (CREMA scales on their backlog)."
  value       = { for k, s in google_pubsub_subscription.agent : k => s.name }
}

output "dlq_subscription" {
  description = "Dead letters, for inspection."
  value       = google_pubsub_subscription.dlq.name
}

output "dlq_handler_subscription" {
  description = "Dead letters that the evaluator workers process (failed tasks are flagged for people), or null if handle_dead_letters is false."
  value       = var.handle_dead_letters ? google_pubsub_subscription.dlq_handler[0].name : null
}

output "firestore_database" {
  description = "Firestore database with the task state."
  value       = google_firestore_database.state.name
}

output "crema_service" {
  description = "CREMA autoscaler service (check its logs for scaling decisions)."
  value       = var.enable_crema ? google_cloud_run_v2_service.crema[0].name : null
}

output "app_image" {
  description = "Agent container image."
  value       = local.app_image
}

output "crema_config" {
  description = "Rendered CREMA configuration."
  value       = local.crema_config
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

output "knowledge_base_uri" {
  description = "Where the agents read the knowledge base from."
  value       = local.knowledge_base_uri
}

output "commands" {
  description = "Commands for testing (run from the repository root)."
  value = {
    submit       = "gcloud storage cp ${local.sample_file} gs://${google_storage_bucket.bucket["inbox"].name}/"
    load_test    = "for i in $(seq 1 10); do gcloud storage cp ${local.sample_file} gs://${google_storage_bucket.bucket["inbox"].name}/load-$i${local.sample_ext}; done"
    results      = "gcloud storage ls gs://${google_storage_bucket.bucket["outbox"].name}/"
    dead_letters = "gcloud pubsub subscriptions pull ${google_pubsub_subscription.dlq.name} --limit 5 --auto-ack"
  }
}

output "traces_url" {
  description = "Trace Explorer: one trace per task, with ADK agent, Gemini, and tool spans (enable_tracing = true)."
  value       = "https://console.cloud.google.com/traces/explorer?project=${var.project_id}"
}
