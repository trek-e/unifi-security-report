# Features and Capabilities Reference

Technical summary of data sources, analysis rules, posture checks, integrations, and delivery outputs implemented in UniFi Security Report.

## Data Collection Sources

| Source | Protocol / Auth | Data Collected |
|--------|-----------------|----------------|
| Legacy Controller REST API | Cookie + `x-csrf-token` | Events (`stat/event`), alarms (`list/alarm`), IPS events (`stat/ips/event`), device stats & temperatures (`stat/device`) |
| UniFi Network Integration API v1 (`v11.0.104`) | `X-API-Key` (Local or Cloud Connector) | Application version (`GET /v1/info`), sites (`GET /v1/sites`), pending devices (`GET /v1/pending-devices`), adopted devices + details + latest statistics, clients, firewall zones, firewall policies, networks, WiFi broadcasts, ACL rules, DNS policies, traffic matching lists, switching (LAGs, MC-LAG domains, switch stacks), WANs, VPN servers/tunnels |
| WebSocket Stream | `wss://` with session cookies | Real-time WiFi events (`sta:sync`, `wu:roam`, `wg:roam`, `wu:roam_radio`, `wg:roam_radio`, `wu:connected`, `wu:disconnected`, `events`) |
| SSH Fallback (PostgreSQL 11+ / MongoDB `<= 10.x`) | Paramiko SSH (key or password; SHA-256/MD5 host-key verification) | Syslog files, PostgreSQL `logs.system_log` (`THREAT%`, port `5434`) on UniFi Network 11+, and MongoDB `ace.alert` (`THREAT_BLOCKED_V3`, port `27117`) on Network `<= 10.x` |

## Analysis Engine & Event Rules

The rule registry contains 30 rules across six categories (`Security`, `Connectivity`, `Performance`, `System`, `Wireless`, `Health`), including the stateful `ClientFlappingRule` (`threshold = 5` roams per client per analysis cycle). Unknown event types are counted and logged without interrupting analysis.

### IPS / IDS & Cybersecure Analysis

- Parses Emerging Threats (`ET <CATEGORY> ...`) and Proofpoint ET PRO (`ET PRO` / `ETPRO`, SID range `2800000`-`2899999`) Suricata signatures.
- Groups threats by signature, separates blocked (`blocked`, `drop`, `reject`) from detected-only (`allowed`, `alert`, `pass`) events, aggregates top source IPs, and attaches category-specific remediation guidance.

### Device Health Monitoring

| Metric | Warning Threshold | Critical Threshold | Source |
|--------|-------------------|--------------------|--------|
| Temperature | `> 80.0°C` | `> 90.0°C` | Legacy `stat/device` (Celsius & Fahrenheit) |
| CPU Usage | `> 80%` | `> 95%` | Legacy `stat/device` or v11 `statistics/latest` |
| Memory Usage | `> 85%` | `> 95%` | Legacy `stat/device` or v11 `statistics/latest` |
| Uptime | `> 90` days | `> 180` days | Legacy `stat/device` or v11 `statistics/latest` |
| Radio TX Retries | `> 15.0%` | `> 30.0%` | v11 `statistics/latest` |
| Device State | `U5G_INCORRECT_TOPOLOGY` | `OFFLINE`, `CONNECTION_INTERRUPTED`, `ISOLATED` | v11 `devices` |
| PoE Port State | `LIMITED` | - | v11 `devices/{deviceId}` |
| Hardware Support | `supported == false` | - | v11 `devices` |

### UniFi Network v11 Posture Analyzer (`V11PostureAnalyzer`)

| Check | Severity | Condition |
|-------|----------|-----------|
| Unadopted Pending Devices | `MEDIUM` | Any device returned by `GET /v1/pending-devices` |
| Permissive External `ALLOW` | `SEVERE` | Enabled custom `ALLOW` policy from an `External` zone with no source or destination `trafficFilter` |
| Disabled Firewall Telemetry | `LOW` | Enabled custom `BLOCK`/`REJECT` policy with `reportFlowEnabled == false` (Insights Flows) or `loggingEnabled == false` (syslog) |
| Available Firmware Updates | `LOW` | Adopted devices with `firmwareUpdatable == true` |

## External Integrations

- **Cloudflare**: Fetches WAF firewall events (GraphQL), DNS analytics (`NOERROR`, `NXDOMAIN`, `SERVFAIL` + query types), and Cloudflare Tunnel health (REST) asynchronously under a per-integration circuit breaker (`fail_max=3`, `reset_timeout=60s`, `30s` timeout).

## Report Output & Delivery

- **Formats**: Escaped HTML email/file report (`report.html`) and plain-text report (`report.txt`), including IPS Threat Summary, Device Health Summary, and Cloudflare Security sections.
- **Email Delivery**: Multipart MIME via SMTP (`SMTP_SSL` on port `465` or `STARTTLS`), BCC-only recipients, `30s` socket timeout, severity-prefixed subject lines.
- **File Delivery**: Atomic writes (`os.replace`) named `unifi-report-YYYY-MM-DD-HHMM.{html,txt}` with collision suffixing and configurable retention cleanup. Automatically used as fallback if email delivery fails.
- **State Persistence**: Tracks last successful run timestamp in `.last_run.json` (UTC ISO-8601) with a 5-minute clock-skew overlap on subsequent runs.
