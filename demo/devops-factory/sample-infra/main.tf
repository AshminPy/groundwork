provider "google" {
  project = var.project_id
  region  = var.region
}

provider "kubernetes" {
  config_path    = var.kubeconfig_path
  config_context = var.kube_context
}

module "namespace" {
  source = "./modules/namespace"

  name                 = "demo-orders"
  service_account_name = "demo-orders"
  gcp_service_account  = google_service_account.demo_orders.email
}

resource "google_service_account" "demo_orders" {
  account_id   = "demo-orders"
  display_name = "demo-orders workload"
  project      = var.project_id
}

resource "google_service_account_iam_member" "workload_identity" {
  service_account_id = google_service_account.demo_orders.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "serviceAccount:${var.project_id}.svc.id.goog[demo-orders/demo-orders]"
}

module "database" {
  source = "./modules/cloudsql"

  project_id    = var.project_id
  region        = var.region
  instance_name = "demo-orders-pg"
  tier          = "db-custom-1-3840"
}
