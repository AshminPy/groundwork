variable "project_id" {
  description = "Example project id."
  type        = string
  default     = "example-project"
}

variable "region" {
  description = "Example region."
  type        = string
  default     = "us-central1"
}

variable "kubeconfig_path" {
  description = "Path to a kubeconfig for the target cluster."
  type        = string
  default     = "~/.kube/config"
}

variable "kube_context" {
  description = "Kubeconfig context for the target cluster."
  type        = string
  default     = "kind-groundwork-demo"
}
