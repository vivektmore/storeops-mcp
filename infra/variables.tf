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
