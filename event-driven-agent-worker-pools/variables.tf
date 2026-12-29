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

# All settings for the sample. Set values in terraform.tfvars; only project_id is required.

# ---------------------------------------------------------------------------
# Project and location
# ---------------------------------------------------------------------------
variable "project_id" {
  description = "Project to deploy the sample into."
  type        = string
}

variable "region" {
  description = "Region for Cloud Run (worker pools and CREMA), buckets, Artifact Registry, Cloud Build, Firestore, and Model Armor."
  type        = string
  default     = "us-central1"
}

variable "name_prefix" {
  description = "Prefix for resource names. Keep it short (service account IDs are limited to 30 characters)."
  type        = string
  default     = "agents"
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,15}$", var.name_prefix))
    error_message = "name_prefix must be 2-16 characters: lowercase letters, digits, and hyphens, starting with a letter."
  }
}

variable "labels" {
  description = "Labels applied to resources that support them."
  type        = map(string)
  default     = { app = "agent-worker-pools", purpose = "poc" }
}

variable "deletion_protection" {
  description = "Deletion protection for the worker pools, the CREMA service, the Firestore database, and buckets that contain files. Keep false for testing so `terraform destroy` works."
  type        = bool
  default     = false
}

# ---------------------------------------------------------------------------
# Model (Gemini on Gemini Enterprise Agent Platform)
# ---------------------------------------------------------------------------
variable "model" {
  description = "Default Gemini model ID for all agents. Override per agent with agents.<name>.model."
  type        = string
  default     = "gemini-3.8-flash"
}

variable "model_location" {
  description = "Agent Platform location for Gemini. 'global' is supported for Gemini foundation models; use a region for data residency."
  type        = string
  default     = "global"
}

variable "use_case" {
  description = "Use case package under app/usecases/ that supplies the agents and prompts: \"contract_review\" (contract risk review before an acquisition)."
  type        = string
  default     = "contract_review"
  validation {
    condition     = can(regex("^[a-z0-9_]+$", var.use_case))
    error_message = "use_case must be a valid Python package name under app/usecases/ (e.g. contract_review)."
  }
}

variable "max_tasks" {
  description = "Maximum number of tasks the coordinator fans out per job (cost guardrail)."
  type        = number
  default     = 40
}

# ---------------------------------------------------------------------------
# Model Armor (optional)
# ---------------------------------------------------------------------------
variable "enable_model_armor" {
  description = "Screen uploaded documents with Model Armor before any agent reads them (coordinator, REST API). Works with any model_location."
  type        = bool
  default     = false
}

variable "model_armor_inline_screening" {
  description = "Also screen every Gemini call inline with Model Armor floor settings (Agent Platform integration). Requires enable_model_armor and a regional model_location: the integration doesn't support the global or multi-region endpoints, and some models (for example, Gemini 3.8 Flash) are only offered there."
  type        = bool
  default     = false
}

variable "model_armor_enforcement" {
  description = "Floor setting enforcement for Gemini calls: INSPECT_AND_BLOCK (block violations) or INSPECT_ONLY (log only)."
  type        = string
  default     = "INSPECT_AND_BLOCK"
  validation {
    condition     = contains(["INSPECT_AND_BLOCK", "INSPECT_ONLY"], var.model_armor_enforcement)
    error_message = "model_armor_enforcement must be INSPECT_AND_BLOCK or INSPECT_ONLY."
  }
}

variable "model_armor_confidence_level" {
  description = "Minimum confidence for prompt injection, jailbreak, and responsible AI filters: LOW_AND_ABOVE, MEDIUM_AND_ABOVE, or HIGH."
  type        = string
  default     = "MEDIUM_AND_ABOVE"
}

variable "model_armor_manage_floor_setting" {
  description = "Let Terraform manage the project's Model Armor floor setting. Set to false if your organization already manages floor settings (the setting is one per project)."
  type        = bool
  default     = true
}

# ---------------------------------------------------------------------------
# Agents: one Cloud Run worker pool each (sizing = the "SKU" of each agent)
# ---------------------------------------------------------------------------
variable "agents" {
  description = <<-EOT
    Per-agent worker pool settings. All three keys (coordinator, specialist, evaluator) are required;
    any field you omit uses the default shown.
    - min_instances / max_instances: bounds CREMA scales between (0 = scale to zero). Without CREMA, min_instances is the fixed instance count.
    - messages_per_instance: CREMA target of undelivered messages per instance.
    - concurrency: messages one instance works on at the same time (Pub/Sub flow control).
    - cpu / memory: Cloud Run instance size, for example "1"/"1Gi", "2"/"2Gi", "4"/"4Gi".
    - model: Gemini model for this agent (default: var.model). For example, a Pro model for the evaluator.
    - model_location: Agent Platform location for this agent's model (default: var.model_location).
      Models are offered in different locations: for example, Gemini 3.8 Flash on global, us, and eu,
      and Gemini 3.1 Pro Preview (gemini-3.1-pro-preview) on global only.
  EOT
  type = map(object({
    min_instances         = optional(number, 0)
    max_instances         = optional(number, 5)
    messages_per_instance = optional(number, 4)
    concurrency           = optional(number, 4)
    cpu                   = optional(string, "1")
    memory                = optional(string, "1Gi")
    model                 = optional(string)
    model_location        = optional(string)
  }))
  default = {
    coordinator = { min_instances = 0, max_instances = 2, messages_per_instance = 1, concurrency = 2 }
    specialist  = { min_instances = 0, max_instances = 10, messages_per_instance = 4, concurrency = 4 }
    evaluator   = { min_instances = 0, max_instances = 5, messages_per_instance = 4, concurrency = 4 }
  }

  validation {
    condition     = alltrue([for k in ["coordinator", "specialist", "evaluator"] : contains(keys(var.agents), k)])
    error_message = "agents must define coordinator, specialist, and evaluator."
  }
  validation {
    condition     = alltrue([for a in values(var.agents) : a.min_instances >= 0 && a.max_instances >= a.min_instances && a.concurrency >= 1])
    error_message = "Each agent needs 0 <= min_instances <= max_instances and concurrency >= 1."
  }
}

variable "max_lease_seconds" {
  description = "How long a worker keeps extending the ack deadline of one message while an agent works."
  type        = number
  default     = 3600
}

variable "vpc_network" {
  description = "Optional: VPC network for Direct VPC egress from the worker pools (for example, to reach private tools). null = no VPC."
  type        = string
  default     = null
}

variable "vpc_subnetwork" {
  description = "Optional: subnetwork for Direct VPC egress. Required if vpc_network is set."
  type        = string
  default     = null
}

variable "vpc_egress" {
  description = "Direct VPC egress mode when vpc_network is set: PRIVATE_RANGES_ONLY or ALL_TRAFFIC."
  type        = string
  default     = "PRIVATE_RANGES_ONLY"
  validation {
    condition     = contains(["PRIVATE_RANGES_ONLY", "ALL_TRAFFIC"], var.vpc_egress)
    error_message = "vpc_egress must be PRIVATE_RANGES_ONLY or ALL_TRAFFIC."
  }
}

# ---------------------------------------------------------------------------
# Autoscaling (CREMA)
# ---------------------------------------------------------------------------
variable "enable_crema" {
  description = "Deploy CREMA to autoscale the worker pools on subscription backlog. If false, worker pools run agents.<name>.min_instances (set it to at least 1)."
  type        = bool
  default     = true
}

variable "crema_config_version" {
  description = "Parameter Manager version ID for the CREMA config. Bump it when you change agent scaling settings."
  type        = string
  default     = "1"
}

# ---------------------------------------------------------------------------
# Pub/Sub
# ---------------------------------------------------------------------------
variable "max_delivery_attempts" {
  description = "Delivery attempts before a message is forwarded to the dead-letter topic (5 to 100). Redeliveries after a worker pool instance is stopped on scale-in count too, so leave headroom above the number of genuine retries you want."
  type        = number
  default     = 10
  validation {
    condition     = var.max_delivery_attempts >= 5 && var.max_delivery_attempts <= 100
    error_message = "max_delivery_attempts must be between 5 and 100."
  }
}

# ---------------------------------------------------------------------------
# Cloud Storage and Firestore
# ---------------------------------------------------------------------------
variable "inbox_object_prefix" {
  description = "Only uploads under this prefix start a job (for example, \"incoming/\"). null = every upload."
  type        = string
  default     = null
}

variable "bucket_retention_days" {
  description = "Delete objects in the inbox, outbox, and work buckets after this many days (a Cloud Storage lifecycle rule). null = keep forever. The knowledge bucket is never affected."
  type        = number
  default     = null
}

variable "job_retention_days" {
  description = "Delete jobs and their tasks from Firestore this many days after they're created (a Firestore TTL policy on expire_at). null = keep forever."
  type        = number
  default     = null
}

# ---------------------------------------------------------------------------
# Monitoring and alerts
# ---------------------------------------------------------------------------
variable "enable_tracing" {
  description = "Export OpenTelemetry traces to Cloud Trace: one span per task, with the ADK agent, Gemini, and tool spans inside it, plus Pub/Sub publish and subscribe spans."
  type        = bool
  default     = true
}

variable "enable_alerts" {
  description = "Create alert policies for dead-lettered messages and stuck backlogs."
  type        = bool
  default     = false
}

variable "alert_notification_channels" {
  description = "Notification channel IDs (projects/<project>/notificationChannels/<id>) for the alert policies."
  type        = list(string)
  default     = []
}

# ---------------------------------------------------------------------------
# Image build
# ---------------------------------------------------------------------------
variable "app_image" {
  description = "Use this image instead of building ./app with Cloud Build."
  type        = string
  default     = null
}

variable "cloud_build_service_account" {
  description = "Service account Cloud Build runs as. Defaults to the Compute Engine default service account."
  type        = string
  default     = null
}
