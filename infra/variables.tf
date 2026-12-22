variable "subscription_id" {
  type        = string
  description = "Azure subscription ID"
}

variable "location" {
  type        = string
  default     = "eastus2"
  description = "Azure region"
}

variable "image" {
  type        = string
  description = "Image for the first apply, e.g. ghcr.io/<owner>/ledgerextract-azure-docai:sha-<commit>; later releases come from the Deploy workflow"
}

variable "github_repo" {
  type        = string
  default     = "vivektmore/ledgerextract-azure-docai"
  description = "Repository part of GitHub's OIDC subject: owner/name, or owner@<owner-id>/name@<repo-id> when the repository uses immutable IDs"
}

variable "extractor_provider" {
  type        = string
  default     = "fake"
  description = "Document extractor (fake or azure)"
}

variable "azure_docintel_endpoint" {
  type        = string
  default     = ""
  description = "Document Intelligence (or multi-service Azure AI) endpoint; empty turns file uploads off"
}

variable "azure_docintel_api_key" {
  type        = string
  default     = ""
  sensitive   = true
  description = "Document Intelligence key"
}

variable "azure_openai_endpoint" {
  type        = string
  default     = ""
  description = "Azure OpenAI endpoint URL"
}

variable "azure_openai_api_key" {
  type        = string
  default     = ""
  sensitive   = true
  description = "Azure OpenAI API key"
}

variable "azure_openai_deployment" {
  type        = string
  default     = "gpt-4o-mini"
  description = "Azure OpenAI chat deployment name"
}

variable "azure_openai_reasoning_effort" {
  type        = string
  default     = ""
  description = "Sent with each model call when set; use none for reasoning models that work best here with reasoning off"
}

variable "input_cost_per_million" {
  type        = string
  default     = "0.15"
  description = "USD per 1M input tokens, used for the cost shown per document"
}

variable "output_cost_per_million" {
  type        = string
  default     = "0.60"
  description = "USD per 1M output tokens, used for the cost shown per document"
}

variable "tags" {
  type = map(string)
  default = {
    project = "ledgerextract-azure-docai"
    managed = "terraform"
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
