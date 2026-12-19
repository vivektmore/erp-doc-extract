variable "location" {
  type    = string
  default = "eastus"
}

variable "resource_group_name" {
  type    = string
  default = "rg-swanvik-ledger-extract"
}

variable "container_image" {
  type = string
}

variable "api_key" {
  type      = string
  sensitive = true
}

variable "postgres_admin_password" {
  type      = string
  sensitive = true
}

variable "postgres_app_password" {
  type      = string
  sensitive = true
}

variable "monthly_budget_usd" {
  description = "Monthly budget for this resource group; alerts fire at 50% and 100%."
  type        = number
  default     = 40
}

variable "budget_contact_emails" {
  description = "Email addresses that receive budget alerts (set in terraform.tfvars, not committed)."
  type        = list(string)

  validation {
    condition     = length(var.budget_contact_emails) > 0
    error_message = "Provide at least one budget alert email."
  }
}
