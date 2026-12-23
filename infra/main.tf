# One always-on VM in Google Cloud's free tier (e2-micro), running compose.yaml.
# An always-on VM, not scale-to-zero: the refund worker must keep running when no request comes in.
terraform {
  required_version = ">= 1.6"
  required_providers {
    google = { source = "hashicorp/google", version = "~> 6.0" }
  }
}

variable "project" { type = string }
variable "region" {
  type    = string
  default = "us-central1" # free tier: us-west1, us-central1, us-east1
}
variable "ssh_public_key" {
  type        = string
  description = "Public key of the CI deploy user"
}
variable "ssh_source_ranges" {
  type        = list(string)
  description = "Who may reach port 22. GitHub-hosted runners have no fixed address; use 0.0.0.0/0 only with key-only login."
}

provider "google" {
  project = var.project
  region  = var.region
}

resource "google_compute_address" "ip" {
  name = "support-agent"
}

resource "google_compute_firewall" "web" {
  name          = "support-agent-web"
  network       = "default"
  source_ranges = ["0.0.0.0/0"]
  target_tags   = ["support-agent"]
  allow {
    protocol = "tcp"
    ports    = ["80", "443"]
  }
}

resource "google_compute_firewall" "ssh" {
  name          = "support-agent-ssh"
  network       = "default"
  source_ranges = var.ssh_source_ranges
  target_tags   = ["support-agent"]
  allow {
    protocol = "tcp"
    ports    = ["22"]
  }
}

# The database lives on the boot disk: keep a week of daily copies.
resource "google_compute_resource_policy" "daily" {
  name   = "support-agent-daily"
  region = var.region
  snapshot_schedule_policy {
    schedule {
      daily_schedule {
        days_in_cycle = 1
        start_time    = "20:00"
      }
    }
    retention_policy { max_retention_days = 7 }
  }
}

resource "google_compute_disk_resource_policy_attachment" "daily" {
  name = google_compute_resource_policy.daily.name
  disk = google_compute_instance.vm.name
  zone = google_compute_instance.vm.zone
}

resource "google_compute_instance" "vm" {
  name         = "support-agent"
  machine_type = "e2-micro"
  zone         = "${var.region}-a"
  tags         = ["support-agent"]

  boot_disk {
    initialize_params {
      image = "debian-cloud/debian-12"
      size  = 30
      type  = "pd-standard"
    }
  }
  network_interface {
    network = "default"
    access_config { nat_ip = google_compute_address.ip.address }
  }
  metadata = {
    ssh-keys       = "deploy:${var.ssh_public_key}"
    startup-script = file("${path.module}/startup.sh")
  }
  lifecycle {
    ignore_changes = [boot_disk[0].initialize_params[0].image] # the database lives on this disk
  }
}

output "ip" { value = google_compute_address.ip.address }
