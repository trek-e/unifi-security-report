# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to it.

## [v0.8.1b] - 2026-12-14

### Changed
- **Backend-Agnostic IPS Threat Reporting**: Replaced stale `"Signature details unavailable via MongoDB."` wording with generic `"Traffic blocked by IPS."` / `"Threat traffic detected by IPS."` descriptions and moved the missing-signature notice (`"Signature details are unavailable via the UniFi API. Check the UniFi Console for full IPS rule details."`) to a single section-level banner.
- **Compact Signature-less IPS Rendering**: Removed redundant `Blocked:` prefixes, duplicate `From:` lines, and repeated boilerplate text on signature-less per-IP blocked threat entries, and updated the section header count to show total events across sources (e.g., `52 events across 30 sources`).

## [v0.8.0b] - 2026-12-12

### Added
- **UniFi Network API v11.0.104+ Integration API**: Added `UnifiIntegrationClient` with `X-API-Key` authentication, Local and Cloud Connector (`api.ui.com`) support, `V11PostureAnalyzer` for firewall/ACL/traffic posture auditing, and v11 device health telemetry.
- **UniFi Network 11+ PostgreSQL IPS Collection**: Added `PostgresIPSCollector` over SSH (port `5434`, database `unifi-network`, table `logs.system_log` for `THREAT%` rows) as the UniFi 11+ successor to MongoDB IPS collection (closes #13).
- **Cloudflare Plain-Text Report Section**: Added `cloudflare_section.txt` template for text report rendering.
- **UniFi v11 API How-To Guide**: Added `docs/how-to/unifi-v11-api.md`.

### Changed
- **Diátaxis Documentation Refactor**: Reorganized `README.md` and `docs/` into Tutorials, How-to Guides, Reference, and Explanation quadrants.

### Fixed
- **Cloudflare HTML Template Crash**: Fixed `UndefinedError` on `get_top_blocked_ips` in `cloudflare_section.html` when `UNIFI_CLOUDFLARE_API_TOKEN` is enabled.
- **State Persistence Timestamps**: Fixed naive vs. timezone-aware timestamp handling in `StateManager`.
- **Reliability & Rule Fixes**: Added SMTP socket timeout, improved empty WebSocket frame handling, and fixed device health, IPS, and wireless analysis rule edge cases.
- **Docker Base Image**: Reverted `Dockerfile` base image from `python:3.15-slim-bookworm` back to `python:3.12-slim-bookworm` for multi-arch wheel compatibility.

## [v0.7.0b] - 2025-05-20

### Added
- **Pagination Support**: `UnifiClient.get_events` now automatically handles pagination, ensuring full event capture in high-volume environments.
- **Stateful Rule Engine**: Introduced `StatefulRule` to support temporal analysis (e.g., detecting client flapping).
- **Client Flapping Detection**: Extracted `ClientFlappingRule` for improved wireless health monitoring.
- **Architecture Refactor**: `AnalysisEngine` is now a pure orchestration component, increasing modularity and testability.

### Changed
- Refactored `AnalysisEngine` to decouple domain logic from orchestration.
- Improved `UnifiClient` reliability with better session management.

## [v0.6.1b] - 2025-05-15

### Added
- **IPS Endpoint Caching**: Optimized API calls by caching discovered IPS endpoints.
- **Improved API Efficiency**: Eliminated redundant integration calls.

### Changed
- Optimized data retrieval patterns for UDM Pro devices.

## [v0.6.0b] - 2025-05-10

### Added
- **MongoDB IPS Reporting**: Enhanced reporting with IP-based grouping and improved visual layout.
- **Docker Healthchecks**: Added robust health monitoring for containerized deployments.

## [v0.5.5b] - 2025-05-01

### Added
- **SSH-based IPS Collection**: Implemented MongoDB querying via SSH as a fallback for UDM Pro devices.

## [v0.4.0a1] - 2025-04-20

### Added
- **Cybersecure Integration**: Automatic detection of Proofpoint ET PRO enhanced signatures.
- **Security Badging**: Visual indicators for Cybersecure-detected threats.

## [v0.3.15a1] - 2025-04-10

### Added
- **WebSocket Support**: Real-time event monitoring for UniFi Network 10.x+.

## [v0.3.5a1] - 2025-04-05

### Added
- **Cloudflare Integration**: WAF event monitoring, DNS analytics, and Cloudflare Tunnel status tracking.

## [v0.3.4a1] - 2025-04-01

### Added
- **Integration Infrastructure**: Core framework for adding external service integrations.

## [v0.3.3a1] - 2025-03-25

### Added
- **Device Health Monitoring**: Real-time tracking of temperature, CPU, memory, and PoE status.

## [v0.3.2a1] - 2025-03-20

### Added
- **Enhanced IPS/IDS Analysis**: Improved threat context and remediation guidance.

## [v0.3.1a1] - 2025-03-15

### Added
- **Wireless Intelligence**: Advanced analysis for roaming, DFS, and RSSI issues.

## [v0.3.0a1] - 2025-03-10

### Added
- **Stateful Analysis**: Introduced state persistence to prevent duplicate reporting across cycles.

## [v0.2.0a1] - 2025-03-01

### Added
- **Initial Release**: Production-ready containerized service with core monitoring capabilities.
