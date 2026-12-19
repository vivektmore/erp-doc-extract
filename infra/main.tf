terraform {
  required_version = ">= 1.7.0"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
  }
}

provider "azurerm" {
  features {}
}

locals {
  common_tags = {
    project = "erp-doc-extract"
    env     = "prod"
    owner   = "vivek"
  }
}

resource "azurerm_resource_group" "main" {
  name     = var.resource_group_name
  location = var.location
  tags     = local.common_tags
}

resource "azurerm_container_app_environment" "main" {
  name                = "cae-swanvik-ledger-extract"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.common_tags

  workload_profile {
    name                  = "Consumption"
    workload_profile_type = "Consumption"
  }
}

resource "azurerm_container_app" "app" {
  name                         = "ca-swanvik-ledger-extract"
  container_app_environment_id = azurerm_container_app_environment.main.id
  resource_group_name          = azurerm_resource_group.main.name
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  tags                         = local.common_tags

  secret {
    name  = "api-key"
    value = var.api_key
  }

  secret {
    name  = "pg-admin-pw"
    value = var.postgres_admin_password
  }

  secret {
    name  = "pg-app-pw"
    value = var.postgres_app_password
  }

  secret {
    name  = "database-url-admin"
    value = "postgresql+psycopg://ledger:${var.postgres_admin_password}@127.0.0.1:5432/ledger"
  }

  secret {
    name  = "database-url-app"
    value = "postgresql+psycopg://ledger_app:${var.postgres_app_password}@127.0.0.1:5432/ledger"
  }

  template {
    min_replicas = 0
    max_replicas = 1

    volume {
      name         = "pgdata"
      storage_type = "EmptyDir"
    }

    container {
      name   = "postgres"
      image  = "postgres:16-alpine"
      cpu    = 0.25
      memory = "0.5Gi"

      env {
        name  = "POSTGRES_USER"
        value = "ledger"
      }
      env {
        name        = "POSTGRES_PASSWORD"
        secret_name = "pg-admin-pw"
      }
      env {
        name  = "POSTGRES_DB"
        value = "ledger"
      }
      env {
        name  = "PGDATA"
        value = "/var/lib/postgresql/data/pgdata"
      }

      volume_mounts {
        name = "pgdata"
        path = "/var/lib/postgresql/data"
      }
    }

    container {
      name   = "app"
      image  = var.container_image
      cpu    = 0.5
      memory = "1Gi"

      env {
        name  = "APP_ENV"
        value = "production"
      }
      env {
        name  = "EXTRACTOR_PROVIDER"
        value = "fake"
      }
      env {
        name  = "ERP_BACKEND"
        value = "mock_erp"
      }
      env {
        name        = "API_KEY"
        secret_name = "api-key"
      }
      env {
        name        = "POSTGRES_APP_PASSWORD"
        secret_name = "pg-app-pw"
      }
      env {
        name        = "DATABASE_URL_ADMIN"
        secret_name = "database-url-admin"
      }
      env {
        name        = "DATABASE_URL_APP"
        secret_name = "database-url-app"
      }

      startup_probe {
        transport               = "HTTP"
        port                    = 8000
        path                    = "/health"
        initial_delay           = 5
        interval_seconds        = 5
        failure_count_threshold = 24
      }
    }
  }

  ingress {
    external_enabled = true
    target_port      = 8000
    traffic_weight {
      percentage      = 100
      latest_revision = true
    }
  }

  lifecycle {
    ignore_changes = [template[0].container[1].image]
  }
}

# Budget alerts on this project's resource group, set before the first deploy.
resource "azurerm_consumption_budget_resource_group" "monthly" {
  name              = "budget-${azurerm_resource_group.main.name}"
  resource_group_id = azurerm_resource_group.main.id
  amount            = var.monthly_budget_usd
  time_grain        = "Monthly"

  time_period {
    start_date = formatdate("YYYY-MM-01'T'00:00:00Z", timestamp())
  }

  notification {
    enabled        = true
    operator       = "GreaterThanOrEqualTo"
    threshold      = 50
    threshold_type = "Actual"
    contact_emails = var.budget_contact_emails
  }

  notification {
    enabled        = true
    operator       = "GreaterThanOrEqualTo"
    threshold      = 100
    threshold_type = "Actual"
    contact_emails = var.budget_contact_emails
  }

  lifecycle {
    ignore_changes = [time_period]
  }
}
