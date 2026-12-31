# About the Architecture

UniFi Security Report is structured as a modular pipeline that transforms raw UniFi network telemetry and logs into deduplicated, plain-English security and health reports.

## Why a Hybrid API Architecture?

With UniFi Network 10.x and 11.x (`v11.0.104`), Ubiquiti expanded the official Integration API (`/proxy/network/integration/v1/...`), authenticated via `X-API-Key` either locally or remotely through the UniFi Cloud Connector. However, the official Integration API and the older controller session API expose different subsets of data:

- **What the official v11 Integration API provides**: structured device inventory and real-time statistics (`cpuUtilizationPct`, `memoryUtilizationPct`, `loadAverage*`, radio `txRetriesPct`, PoE `LIMITED` port states, hardware support flags), unadopted pending devices, client lists, and zone-based firewall policies—including v11's `reportFlowEnabled` flag for Insights Flows.
- **What the official v11 Integration API omits**: system events, alarms, syslog/audit entries, IDS/IPS threat alerts, and device temperature sensors.

Because neither API alone covers every monitoring need, the scanner supports three modes:

- **Hybrid (`auto` with `api_key` set)**: Combines the local session/WebSocket client (including UniFi 11+ v2 `system-log/all` events and `/stat/device` temperatures/uplink speeds, with SSH PostgreSQL fallback) with the official `UnifiIntegrationClient` (for v11 telemetry, pending devices, and firewall posture).
- **Integration-only (`integration`)**: Uses only `X-API-Key` (locally or via Cloud Connector) when local admin credentials are unavailable or remote Cloud Connector access is required, trading away event-log and temperature visibility.
- **Legacy (`legacy` or `auto` without `api_key`)**: Uses cookie/CSRF session auth (including UniFi 11+ v2 `system-log/all` HTTP API), WebSockets, and optional SSH PostgreSQL fallback without an Integration API key.

## Pipeline Design

Data flows through four decoupled stages:

- **Collection & Normalization**: `LogCollector` merges real-time WebSocket WiFi/device frames (`WSLogCollector`) with REST events, v2 `system-log/all` operational/security events, and `/stat/device` health telemetry (`APILogCollector`), falling back to SSH PostgreSQL (`PostgresSystemLogCollector` / `PostgresIPSCollector`) only when configured and needed. Raw records are normalized into timezone-aware `LogEntry` models so downstream stages are independent of controller type.
- **Transport Security (PQC)**: All outbound HTTPS, WebSocket, and SMTP connections use `create_pqc_ssl_context()` (TLS 1.2+ with OpenSSL 3.5+ NIST FIPS 203 ML-KEM hybrid groups), and SSH connections use Paramiko 5+ (`mlkem768x25519-sha256`) with legacy SHA-1 KEX and CBC ciphers disabled.
- **Analysis**: `AnalysisEngine` evaluates stateless event rules alongside stateful rules such as `ClientFlappingRule`, resetting and finalizing stateful rules per cycle to guarantee batch independence. In parallel, specialized analyzers evaluate IPS/Cybersecure signatures (`IPSAnalyzer`), device health metrics (`DeviceHealthAnalyzer`), and v11 network posture (`V11PostureAnalyzer`).
- **Deduplication**: `FindingStore` clusters repeated occurrences of the same `(event_type, device_mac)` within a configurable 1-hour window while preserving separate incidents outside that window.
- **Delivery & State**: Reports are rendered to escaped HTML and plain text, enriched with optional external integrations (such as Cloudflare WAF, DNS, and Tunnel data protected by a circuit breaker), and delivered via SMTP or atomic file writes. State (`.last_run.json`) is updated only after delivery succeeds so transient outages do not lose events.

For configuration options and thresholds, see the [Configuration Reference](../reference/configuration.md) and [Features and Capabilities Reference](../reference/features.md).
