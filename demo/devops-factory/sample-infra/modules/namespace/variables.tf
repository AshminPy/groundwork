variable "name" {
  description = "Namespace name."
  type        = string
}

variable "service_account_name" {
  description = "Kubernetes service account name."
  type        = string
}

variable "gcp_service_account" {
  description = "Email of the Google service account bound through workload identity."
  type        = string
}
