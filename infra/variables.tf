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
  description = "GitHub repository (owner/name) allowed to deploy through OIDC."
  type        = string
  default     = "vivektmore/storeops-mcp"
}

variable "bootstrap_api_key" {
  description = "API key created on first start so the HTTP endpoint can be called."
  type        = string
  sensitive   = true
}

variable "image" {
  description = "Image for the app container. The default is a public placeholder; the deploy workflow replaces it with the GHCR image."
  type        = string
  default     = "mcr.microsoft.com/k8se/quickstart:latest"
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
