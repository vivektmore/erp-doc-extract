# ADR 0001: Pluggable OCR and LLM Extractor Protocol

## Context
Production extraction uses Azure Document Intelligence + Azure OpenAI, while CI and local development must run deterministically without external credentials.

## Decision
Define a `DocumentExtractor` protocol returning typed `ExtractionResult` payloads with per-field confidence scores, backed by `FakeExtractor`, `AzureDocIntelExtractor`, and `OllamaExtractor`.

## Consequences
All validation, review, and ERP posting paths are exercised in CI without API spend, and live Azure runs swap in via `EXTRACTOR_PROVIDER=azure`.
