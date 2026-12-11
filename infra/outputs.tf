output "app_url" {
  description = "Public base URL of the server; the MCP endpoint and /health live under it."
  value       = "https://${azurerm_container_app.app.ingress[0].fqdn}"
}

# The three values below go into the GitHub "production" environment as secrets
# AZURE_CLIENT_ID, AZURE_TENANT_ID and AZURE_SUBSCRIPTION_ID (they are identifiers, not credentials).
output "azure_client_id" {
  value = azuread_application.deploy.client_id
}

output "azure_tenant_id" {
  value = data.azuread_client_config.current.tenant_id
}

output "azure_subscription_id" {
  value = var.subscription_id
}
