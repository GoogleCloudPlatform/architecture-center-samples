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
# Model Armor (optional: enable_model_armor = true)
#
# Two layers:
# 1. Document screening (enable_model_armor): a template that the coordinator
#    calls through the REST API to screen each uploaded document, including
#    PDFs, before any agent reads it. Works with any model location.
# 2. Inline screening (model_armor_inline_screening): floor settings with the
#    native Agent Platform integration. Agent Platform screens every Gemini call
#    (prompts and responses) without code changes. Text only, regional model
#    endpoints only, and fail-open if Model Armor is unavailable.
# ---------------------------------------------------------------------------
locals {
  model_armor_location = coalesce(var.model_armor_location, local.wp_region)
  model_armor_template = "projects/${var.project_id}/locations/${local.model_armor_location}/templates/${var.name_prefix}-documents"
  aiplatform_agent     = "serviceAccount:service-${data.google_project.this.number}@gcp-sa-aiplatform.iam.gserviceaccount.com"
}

resource "google_model_armor_template" "documents" {
  count       = var.enable_model_armor ? 1 : 0
  project     = var.project_id
  location    = local.model_armor_location
  template_id = "${var.name_prefix}-documents"
  labels      = var.labels

  filter_config {
    pi_and_jailbreak_filter_settings {
      filter_enforcement = "ENABLED"
      confidence_level   = var.model_armor_confidence_level
    }
    malicious_uri_filter_settings {
      filter_enforcement = "ENABLED"
    }
    rai_settings {
      dynamic "rai_filters" {
        for_each = var.model_armor_rai_filters
        content {
          filter_type      = rai_filters.value
          confidence_level = var.model_armor_confidence_level
        }
      }
    }
  }

  template_metadata {
    log_sanitize_operations = true
  }

  depends_on = [google_project_service.apis]
}

resource "google_model_armor_floorsetting" "project" {
  count                            = var.enable_model_armor && var.model_armor_inline_screening && var.model_armor_manage_floor_setting ? 1 : 0
  parent                           = "projects/${var.project_id}"
  location                         = "global"
  enable_floor_setting_enforcement = true
  integrated_services              = ["AI_PLATFORM"]

  filter_config {
    pi_and_jailbreak_filter_settings {
      filter_enforcement = "ENABLED"
      confidence_level   = var.model_armor_confidence_level
    }
    malicious_uri_filter_settings {
      filter_enforcement = "ENABLED"
    }
    rai_settings {
      dynamic "rai_filters" {
        for_each = var.model_armor_rai_filters
        content {
          filter_type      = rai_filters.value
          confidence_level = var.model_armor_confidence_level
        }
      }
    }
  }

  ai_platform_floor_setting {
    # The provider accepts exactly one of these two, so the other is left unset.
    inspect_and_block    = var.model_armor_enforcement == "INSPECT_AND_BLOCK" ? true : null
    inspect_only         = var.model_armor_enforcement == "INSPECT_ONLY" ? true : null
    enable_cloud_logging = true
  }

  lifecycle {
    precondition {
      condition = alltrue([
        for a in values(var.agents) : !contains(["global", "us", "eu"], coalesce(a.model_location, var.model_location))
      ])
      error_message = "Model Armor inline screening supports regional model endpoints only. Set model_location to a region where your model is available, or set model_armor_inline_screening = false (document screening still works)."
    }
  }

  depends_on = [google_project_iam_member.aiplatform_agent_model_armor]
}

# Agent Platform calls Model Armor on the agents' behalf for inline screening.
# If this fails because the service agent doesn't exist yet, run `terraform apply` again.
resource "google_project_iam_member" "aiplatform_agent_model_armor" {
  count      = var.enable_model_armor && var.model_armor_inline_screening ? 1 : 0
  project    = var.project_id
  role       = "roles/modelarmor.user"
  member     = local.aiplatform_agent
  depends_on = [google_project_service.apis]
}

# The coordinator screens uploaded documents with the template.
resource "google_project_iam_member" "coordinator_model_armor" {
  count   = var.enable_model_armor ? 1 : 0
  project = var.project_id
  role    = "roles/modelarmor.user"
  member  = "serviceAccount:${google_service_account.agent["coordinator"].email}"
}
