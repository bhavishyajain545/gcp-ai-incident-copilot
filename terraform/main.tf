# The incident copilot's alert source: a Cloud Monitoring policy on container restarts in demo-apps, notifying the
# copilot's webhook (through the Cloudflare Tunnel) with a token from Secret Manager. Everything else comes from
# projects 1-3 on the same cluster.
terraform {
  required_version = ">= 1.6"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 6.30, < 8"
    }
  }
}

provider "google" {
  project               = var.project_id
  region                = var.region
  user_project_override = true
  billing_project       = var.project_id
}

variable "project_id" { type = string }
variable "region" {
  type    = string
  default = "us-central1"
}
variable "domain" { type = string }
variable "github_repo" { type = string }
variable "watch_namespace" {
  type    = string
  default = "demo-apps"
}

data "google_secret_manager_secret_version" "platform" {
  secret = "platform-secrets"
}

locals {
  hook_token = jsondecode(data.google_secret_manager_secret_version.platform.secret_data)["INCIDENT_HOOK_TOKEN"]
}

resource "google_project_service" "monitoring" {
  service            = "monitoring.googleapis.com"
  disable_on_destroy = false
}

resource "google_monitoring_notification_channel" "copilot" {
  display_name = "incident copilot (webhook)"
  type         = "webhook_tokenauth"
  labels = {
    url = "https://incident.${var.domain}/hooks/gcm?token=${local.hook_token}"
  }
  depends_on = [google_project_service.monitoring]
}

resource "google_monitoring_alert_policy" "restarts" {
  display_name = "demo-apps: containers restarting"
  combiner     = "OR"
  documentation {
    content   = "Containers in ${var.watch_namespace} are restarting (crash loop). The incident copilot opens an incident, investigates through the MCP gateway and proposes a fix for an admin to approve."
    mime_type = "text/markdown"
  }
  conditions {
    display_name = "restarts > 1 per minute in ${var.watch_namespace}"
    condition_threshold {
      filter          = "resource.type = \"k8s_container\" AND resource.labels.namespace_name = \"${var.watch_namespace}\" AND metric.type = \"kubernetes.io/container/restart_count\""
      comparison      = "COMPARISON_GT"
      threshold_value = 1
      duration        = "0s"
      aggregations {
        alignment_period     = "60s"
        per_series_aligner   = "ALIGN_DELTA"
        cross_series_reducer = "REDUCE_SUM"
        group_by_fields      = ["resource.labels.namespace_name"]
      }
      trigger { count = 1 }
    }
  }
  alert_strategy {
    auto_close = "1800s"
  }
  notification_channels = [google_monitoring_notification_channel.copilot.id]
}

resource "google_logging_project_sink" "incident" {
  name                   = "incident-copilot"
  destination            = "bigquery.googleapis.com/projects/${var.project_id}/datasets/audit"
  filter                 = "resource.type=\"k8s_container\" AND resource.labels.namespace_name=\"incident\""
  unique_writer_identity = true
  bigquery_options { use_partitioned_tables = true }
}

resource "google_bigquery_dataset_iam_member" "sink_writer" {
  dataset_id = "audit"
  role       = "roles/bigquery.dataEditor"
  member     = google_logging_project_sink.incident.writer_identity
}

output "alert_policy" { value = google_monitoring_alert_policy.restarts.name }
