output "app_url" {
  value       = "https://${azurerm_container_app.app.ingress[0].fqdn}"
  description = "Public HTTPS URL of the app"
}

output "deploy_client_id" {
  value       = azuread_application.deploy.client_id
  description = "Client ID GitHub Actions uses to deploy through OIDC"
}

output "api_key" {
  value       = random_password.api_key.result
  sensitive   = true
  description = "Generated API key for the review page and the API"
}
