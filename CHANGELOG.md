# Changelog

All notable changes to this project are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Email the owner when the app fails (#27)
- Add kill switch, CodeQL, SBOM and security policy (#26)

### Changed

- Rename references to ledgerextract-azure-docai (#18)

### Documentation

- Add jump links under the README video
- Order README sections by build lifecycle (#30)
- Merge the two production sections into one (#29)
- Show code scanning, SBOM, security policy and kill switch in the readiness table (#28)
- Add production readiness table and operations guide (#24)
- Add Upwork link to the hire section (#25)
- Link the walkthrough video (#23)
- Compress the README GIF so the page loads faster (#22)
- Use the new repository name in the remaining places (#19)

### Maintenance

- Set the monthly budget in the billing currency (#21)
- Name the image and Azure resources after the repository (#20)

## [1.0.0] - 2026-12-19

### Added

- Read scanned invoices and make the live pipeline work (#16)
- Add PII/secret log redaction, sync uv 0.14.0, and prepare workflow hardening parity (#9)
- Initial implementation of erp-doc-extract

### Fixed

- Find migrations in the container and run the quick start in CI (#15)
- Check cumulative PO balance and PO status; harden settings (#11)
- Move DB URLs to secrets, add Consumption profile/PGDATA/probe, and upgrade azurerm to ~> 5.16 (#8)
- Use psycopg sql.Literal for role DDL and --no-cov on Postgres CI step

### Documentation

- Add a recording of the review page (#17)
- Add Production & Engineering Standards and team customization sections (#10)

### Build and CI

- Commit the Terraform provider lockfile and init with -lockfile=readonly (#13)
- Pin actions to SHAs and add pip-audit, Trivy and banned-word checks (#12)

### Maintenance

- Standardize copyright holder name to Vivek More (#14)
- Align dependabot, workflows, and pre-commit with reference repos

