variable "subscription_id" {
  description = "Azure subscription that hosts the resource group."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
  default     = "eastus"
}

variable "github_repo" {
  description = <<-EOT
    Repository part of the GitHub OIDC subject allowed to deploy. Newer repositories
    present the immutable form owner@ownerId/name@repoId (both ids are public; a
    failed azure/login step prints the exact subject).
  EOT
  type        = string
  default     = "vivektmore@13122068/storeops-mcp@1492496466"
}

variable "bootstrap_api_key" {
  description = "API key created on first start so the HTTP endpoint can be called."
  type        = string
  sensitive   = true
}

variable "image" {
  description = "Image for the app container on first apply: the GHCR sha tag built by the deploy workflow image job (ghcr.io/vivektmore/storeops-mcp:sha-<sha>) or one pushed from a local build. Later deploys change it through the workflow."
  type        = string
}

variable "tags" {
  description = "Tags applied to every taggable resource."
  type        = map(string)
  default = {
    project = "storeops-mcp"
    env     = "prod"
    owner   = "vivek"
  }
}

variable "monthly_budget_amount" {
  description = "Monthly budget for this resource group, in the subscription's billing currency (USD, EUR, INR, ...); alerts fire at 50% and 100%. No default, because the same number means a different amount in each currency."
  type        = number
}

variable "budget_contact_emails" {
  description = "Email addresses that receive budget and failure alerts (set in terraform.tfvars, not committed)."
  type        = list(string)

  validation {
    condition     = length(var.budget_contact_emails) > 0
    error_message = "Provide at least one budget alert email."
  }
}

variable "automation_paused" {
  description = "Kill switch: true pauses automated actions (see docs/operations.md)."
  type        = bool
  default     = false
}
