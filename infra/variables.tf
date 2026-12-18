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
