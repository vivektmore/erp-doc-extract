# ADR 0004: Idempotent ERP Connector Protocol (Mock ERP + QuickBooks Online)

## Context
Retried HTTP requests or duplicate email attachments must never create duplicate bills in QuickBooks or an ERP.

## Decision
Abstract posting behind `ERPConnector` (`LocalMockERPConnector` and `QuickBooksOnlineConnector`) keyed by unique `(vendor_name, document_number)` and document `source_id`.

## Consequences
Re-submitting an already-posted document returns the existing ERP reference idempotently.
