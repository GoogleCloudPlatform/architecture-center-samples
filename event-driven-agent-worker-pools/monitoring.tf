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

# ---------------------------------------------------------------------------
# Observability as code: a log-based metric for pipeline events, a Cloud
# Monitoring dashboard (backlog, instances, scaling, events, task duration from
# the built-in Pub/Sub ack latency metric, logs), and optional alert policies. These replace custom status and log scripts.
# ---------------------------------------------------------------------------
locals {
  pool_names     = [for k in keys(local.agent_io) : "${var.name_prefix}-${k}"]
  pool_filter    = join(" OR ", [for n in local.pool_names : "\"${n}\""])
  pipeline_logs  = "resource.type=\"cloud_run_worker_pool\" AND resource.labels.worker_pool_name=(${local.pool_filter}) AND (jsonPayload.logger=\"worker\" OR severity>=WARNING)"
  dashboard_name = "${var.name_prefix} agent worker pools"

  # Agent task duration per agent: p50 and p95 of the built-in Pub/Sub ack
  # latency (time from delivery to acknowledgment), so the app logs nothing extra.
  task_duration_widget = {
    title = "Agent task duration, p50 and p95 (ms, Pub/Sub ack latency)"
    xyChart = {
      dataSets = [for p in ["50", "95"] : {
        plotType       = "LINE"
        legendTemplate = "p${p} $${resource.labels.subscription_id}"
        timeSeriesQuery = {
          timeSeriesFilter = {
            filter = "metric.type=\"pubsub.googleapis.com/subscription/ack_latencies\" resource.type=\"pubsub_subscription\" resource.label.subscription_id=monitoring.regex.full_match(\"${var.name_prefix}-(coordinator|specialist|evaluator)\")"
            aggregation = {
              alignmentPeriod    = "60s"
              perSeriesAligner   = "ALIGN_PERCENTILE_${p}"
              crossSeriesReducer = "REDUCE_MAX"
              groupByFields      = ["resource.label.subscription_id"]
            }
          }
        }
      }]
      thresholds = [{ value = 600000, label = "Pub/Sub push deadline (10 min)" }]
    }
  }

  # Helper to build an XY chart tile.
  xy = {
    for k, v in {
      backlog = {
        title  = "Backlog per agent (undelivered messages)"
        filter = "metric.type=\"pubsub.googleapis.com/subscription/num_undelivered_messages\" resource.type=\"pubsub_subscription\" resource.label.subscription_id=monitoring.regex.full_match(\"${var.name_prefix}-(coordinator|specialist|evaluator)\")"
        group  = "resource.label.subscription_id"
        align  = "ALIGN_MAX"
      }
      age = {
        title  = "Oldest unacked message age (seconds)"
        filter = "metric.type=\"pubsub.googleapis.com/subscription/oldest_unacked_message_age\" resource.type=\"pubsub_subscription\" resource.label.subscription_id=monitoring.regex.full_match(\"${var.name_prefix}-(coordinator|specialist|evaluator)\")"
        group  = "resource.label.subscription_id"
        align  = "ALIGN_MAX"
      }
      instances = {
        title  = "Worker pool instances"
        filter = "metric.type=\"run.googleapis.com/container/instance_count\" resource.type=\"cloud_run_worker_pool\" resource.label.worker_pool_name=monitoring.regex.full_match(\"${var.name_prefix}-(coordinator|specialist|evaluator)\")"
        group  = "resource.label.worker_pool_name"
        align  = "ALIGN_MAX"
      }
      crema = {
        title  = "CREMA requested instances"
        filter = "metric.type=\"custom.googleapis.com/requested_instance_count\""
        group  = ""
        align  = "ALIGN_MAX"
      }
      events = {
        title  = "Pipeline events per minute"
        filter = "metric.type=\"logging.googleapis.com/user/${var.name_prefix}_pipeline_events\" resource.type=\"cloud_run_worker_pool\""
        group  = "metric.label.event"
        align  = "ALIGN_SUM"
      }
      gemini_requests = {
        title  = "Gemini requests per minute (by response code)"
        filter = "metric.type=\"aiplatform.googleapis.com/publisher/online_serving/model_invocation_count\" resource.type=\"aiplatform.googleapis.com/PublisherModel\""
        group  = "metric.label.response_code"
        align  = "ALIGN_SUM"
      }
      gemini_latency = {
        title   = "Gemini request latency, p95 (ms)"
        filter  = "metric.type=\"aiplatform.googleapis.com/publisher/online_serving/model_invocation_latencies\" resource.type=\"aiplatform.googleapis.com/PublisherModel\""
        group   = ""
        align   = "ALIGN_PERCENTILE_95"
        reducer = "REDUCE_MAX"
      }
      gemini_tokens = {
        title  = "Gemini tokens per minute (input and output)"
        filter = "metric.type=\"aiplatform.googleapis.com/publisher/online_serving/token_count\" resource.type=\"aiplatform.googleapis.com/PublisherModel\""
        group  = "metric.label.type"
        align  = "ALIGN_SUM"
      }
      dead_letters = {
        title  = "Dead-lettered messages"
        filter = "metric.type=\"pubsub.googleapis.com/subscription/dead_letter_message_count\" resource.type=\"pubsub_subscription\""
        group  = "resource.label.subscription_id"
        align  = "ALIGN_SUM"
      }
    } :
    k => {
      title = v.title
      xyChart = {
        dataSets = [{
          plotType = "LINE"
          timeSeriesQuery = {
            timeSeriesFilter = {
              filter = v.filter
              aggregation = merge(
                { alignmentPeriod = "60s", perSeriesAligner = v.align, crossSeriesReducer = try(v.reducer, "REDUCE_SUM") },
                v.group == "" ? {} : { groupByFields = [v.group] },
              )
            }
          }
        }]
      }
    }
  }
}

resource "google_logging_metric" "pipeline_events" {
  project = var.project_id
  name    = "${var.name_prefix}_pipeline_events"
  filter  = "resource.type=\"cloud_run_worker_pool\" AND resource.labels.worker_pool_name=(${local.pool_filter}) AND jsonPayload.logger=\"worker\""

  metric_descriptor {
    metric_kind  = "DELTA"
    value_type   = "INT64"
    display_name = "Agent pipeline events"
    labels {
      key         = "event"
      value_type  = "STRING"
      description = "Event name, for example task completed"
    }
    labels {
      key         = "worker_pool"
      value_type  = "STRING"
      description = "Worker pool that logged the event"
    }
  }

  label_extractors = {
    event       = "EXTRACT(jsonPayload.message)"
    worker_pool = "EXTRACT(resource.labels.worker_pool_name)"
  }

  depends_on = [google_project_service.apis]
}

resource "google_monitoring_dashboard" "agents" {
  project = var.project_id
  dashboard_json = jsonencode({
    displayName = local.dashboard_name
    mosaicLayout = {
      columns = 48
      tiles = [
        { xPos = 0, yPos = 0, width = 24, height = 16, widget = local.xy.backlog },
        { xPos = 24, yPos = 0, width = 24, height = 16, widget = local.xy.instances },
        { xPos = 0, yPos = 16, width = 24, height = 16, widget = local.xy.age },
        { xPos = 24, yPos = 16, width = 24, height = 16, widget = local.xy.crema },
        { xPos = 0, yPos = 32, width = 24, height = 16, widget = local.xy.events },
        { xPos = 24, yPos = 32, width = 24, height = 16, widget = local.xy.dead_letters },
        { xPos = 0, yPos = 48, width = 16, height = 16, widget = local.xy.gemini_requests },
        { xPos = 16, yPos = 48, width = 16, height = 16, widget = local.xy.gemini_latency },
        { xPos = 32, yPos = 48, width = 16, height = 16, widget = local.xy.gemini_tokens },
        { xPos = 0, yPos = 64, width = 48, height = 16, widget = local.task_duration_widget },
        {
          xPos = 0, yPos = 80, width = 48, height = 24
          widget = {
            title     = "Agent pipeline logs (job_id, task_id, verdicts, errors)"
            logsPanel = { filter = local.pipeline_logs, resourceNames = ["projects/${var.project_id}"] }
          }
        },
      ]
    }
  })

  depends_on = [google_logging_metric.pipeline_events]
}

# --- Optional alerts -----------------------------------------------------------
resource "google_monitoring_alert_policy" "dead_letters" {
  count                 = var.enable_alerts ? 1 : 0
  project               = var.project_id
  display_name          = "${var.name_prefix}: messages in the dead-letter topic"
  combiner              = "OR"
  notification_channels = var.alert_notification_channels

  conditions {
    display_name = "Undelivered messages on ${var.name_prefix}-dlq > 0"
    condition_threshold {
      filter          = "metric.type=\"pubsub.googleapis.com/subscription/num_undelivered_messages\" resource.type=\"pubsub_subscription\" resource.label.subscription_id=\"${google_pubsub_subscription.dlq.name}\""
      comparison      = "COMPARISON_GT"
      threshold_value = 0
      duration        = "0s"
      aggregations {
        alignment_period   = "60s"
        per_series_aligner = "ALIGN_MAX"
      }
    }
  }

  documentation {
    content = "Agent tasks failed ${var.max_delivery_attempts} times and were dead-lettered. Inspect them with: gcloud pubsub subscriptions pull ${google_pubsub_subscription.dlq.name} --limit 5"
  }
}

resource "google_monitoring_alert_policy" "stuck_backlog" {
  count                 = var.enable_alerts ? 1 : 0
  project               = var.project_id
  display_name          = "${var.name_prefix}: agent backlog is stuck"
  combiner              = "OR"
  notification_channels = var.alert_notification_channels

  conditions {
    display_name = "Oldest unacked message older than ${var.alert_backlog_age_seconds}s"
    condition_threshold {
      filter          = "metric.type=\"pubsub.googleapis.com/subscription/oldest_unacked_message_age\" resource.type=\"pubsub_subscription\" resource.label.subscription_id=monitoring.regex.full_match(\"${var.name_prefix}-(coordinator|specialist|evaluator)\")"
      comparison      = "COMPARISON_GT"
      threshold_value = var.alert_backlog_age_seconds
      duration        = "300s"
      aggregations {
        alignment_period   = "60s"
        per_series_aligner = "ALIGN_MAX"
      }
    }
  }

  documentation {
    content = "Work has waited longer than expected. Check the CREMA service logs (scaling) and the worker pool logs (errors)."
  }
}
