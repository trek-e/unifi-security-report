# Configuration Reference

All settings use the `UNIFI_` prefix when set via environment variables, or the corresponding snake_case key in a YAML file pointed to by `CONFIG_PATH`.

## Precedence

Configuration sources are evaluated in the following order (highest priority first):

1. Constructor arguments (internal/programmatic)
2. Environment variables (`UNIFI_*`) and Docker secrets (`UNIFI_*_FILE`)
3. `.env` file in the working directory
4. YAML file specified by `CONFIG_PATH`
5. Default values

## Connection & Legacy Controller Authentication

| Variable | YAML Key | Description | Default |
|----------|----------|-------------|---------|
| `UNIFI_HOST` | `host` | Controller hostname or IP address. Required unless `console_id` is set in Integration mode. | `""` |
| `UNIFI_USERNAME` | `username` | Local admin username (must not be a cloud SSO account). Required when `api_key` is unset or `api_mode=legacy`. | `""` |
| `UNIFI_PASSWORD` | `password` | Local admin password (or use `UNIFI_PASSWORD_FILE`). | `""` |
| `UNIFI_PORT` | `port` | Controller port (`1`-`65535`). Auto-detected from `443`, `8443`, `11443` when unset. | `None` |
| `UNIFI_VERIFY_SSL` | `verify_ssl` | Verify TLS certificates for local HTTPS and WebSocket connections. Set `false` for self-signed certs. | `true` |
| `UNIFI_SITE` | `site` | Site name (`internalReference`, `name`, or UUID in v11 API). Auto-selected if only one site exists. | `None` |
| `UNIFI_CONNECT_TIMEOUT` | `connect_timeout` | HTTP request timeout in seconds (`> 0`). Capped at `25`s for Cloud Connector. | `10` |
| `UNIFI_MAX_RETRIES` | `max_retries` | Maximum retry attempts on transient connection/timeout failures (`>= 0`). | `5` |

## UniFi Network Integration API (v11.x+)

| Variable | YAML Key | Description | Default |
|----------|----------|-------------|---------|
| `UNIFI_API_KEY` | `api_key` | Integration API key sent via `X-API-Key` header (or use `UNIFI_API_KEY_FILE`). | `None` |
| `UNIFI_CONSOLE_ID` | `console_id` | UniFi Cloud Connector console ID. Routes Integration API calls via `https://api.ui.com`. | `None` |
| `UNIFI_API_MODE` | `api_mode` | `auto` (hybrid when `api_key` is set), `legacy` (cookie/CSRF only), or `integration` (v1 API only). | `auto` |

See [How to connect to UniFi Network 11 with an API key](../how-to/unifi-v11-api.md) for setup recipes and [About the Architecture](../explanation/architecture.md) for mode trade-offs.

## Schedule & Lookback

| Variable | YAML Key | Description | Default |
|----------|----------|-------------|---------|
| `UNIFI_SCHEDULE_PRESET` | `schedule_preset` | Named preset: `daily_8am`, `daily_6pm`, `weekly_monday_8am`, `weekly_friday_5pm`. Mutually exclusive with `schedule_cron`. | `None` |
| `UNIFI_SCHEDULE_CRON` | `schedule_cron` | 5-field cron expression (`min hour day month weekday`). Mutually exclusive with `schedule_preset`. | `None` |
| `UNIFI_SCHEDULE_TIMEZONE` | `schedule_timezone` | IANA timezone for schedule triggers (e.g., `America/New_York`). | `UTC` |
| `UNIFI_INITIAL_LOOKBACK_HOURS` | `initial_lookback_hours` | Hours of history to process on first run (`1`-`720`). | `24` |

## Email Delivery

| Variable | YAML Key | Description | Default |
|----------|----------|-------------|---------|
| `UNIFI_EMAIL_ENABLED` | `email_enabled` | Enable SMTP email delivery. | `false` |
| `UNIFI_SMTP_HOST` | `smtp_host` | SMTP server hostname. Required when `email_enabled=true`. | `None` |
| `UNIFI_SMTP_PORT` | `smtp_port` | SMTP port (`587` STARTTLS, `465` implicit TLS). | `587` |
| `UNIFI_SMTP_USER` | `smtp_user` | SMTP authentication username. | `None` |
| `UNIFI_SMTP_PASSWORD` | `smtp_password` | SMTP authentication password (or use `UNIFI_SMTP_PASSWORD_FILE`). | `None` |
| `UNIFI_SMTP_USE_TLS` | `smtp_use_tls` | Enable TLS encryption (`SMTP_SSL` on port `465`, `STARTTLS` otherwise). | `true` |
| `UNIFI_EMAIL_FROM` | `email_from` | Sender (`From`) address. | `unifi-scanner@localhost` |
| `UNIFI_EMAIL_RECIPIENTS` | `email_recipients` | Comma-separated recipient email addresses (all delivered via BCC). | `""` |
| `UNIFI_TIMEZONE` | `timezone` | Display timezone for report timestamps, email subjects, and filenames. Falls back to `schedule_timezone` when `UTC`. | `UTC` |

## File Output

| Variable | YAML Key | Description | Default |
|----------|----------|-------------|---------|
| `UNIFI_FILE_ENABLED` | `file_enabled` | Enable file output delivery. | `false` |
| `UNIFI_FILE_OUTPUT_DIR` | `file_output_dir` | Directory for report files and `.last_run.json` state. Required when `file_enabled=true`. | `None` |
| `UNIFI_FILE_FORMAT` | `file_format` | Output format: `html`, `text`, or `both`. | `both` |
| `UNIFI_FILE_RETENTION_DAYS` | `file_retention_days` | Days to retain report files (`0` = keep forever). | `30` |

## SSH & Database IPS Fallback (PostgreSQL 11+ / MongoDB <= 10.x)

Applies to log fallback, PostgreSQL IPS collection (`logs.system_log` on port `5434`) on UniFi Network 11+, and MongoDB IPS collection (`ace.alert` on port `27117`) on UniFi Network 10.x and earlier (see [About IPS/IDS Data Collection](../explanation/ips-collection.md)).

| Variable | YAML Key | Description | Default |
|----------|----------|-------------|---------|
| `UNIFI_SSH_ENABLED` | `ssh_enabled` | Enable SSH fallback when API results are insufficient. | `true` |
| `UNIFI_SSH_USERNAME` | `ssh_username` | SSH username (defaults to `username` for log collector, `root` for PostgreSQL/MongoDB IPS). | `None` |
| `UNIFI_SSH_PASSWORD` | `ssh_password` | SSH password (if not using key-based authentication). | `None` |
| `UNIFI_SSH_KEY_PATH` | `ssh_key_path` | Path to SSH private key file. | `None` |
| `UNIFI_SSH_KEY_PASSPHRASE` | `ssh_key_passphrase` | Passphrase for encrypted SSH private key. | `None` |
| `UNIFI_SSH_HOST_KEY_FINGERPRINT` | `ssh_host_key_fingerprint` | Expected host key fingerprint (`SHA256:...` or MD5 hex) for strict verification. | `None` |
| `UNIFI_SSH_TIMEOUT` | `ssh_timeout` | SSH command timeout in seconds (`5.0`-`300.0`). | `30.0` |

## WebSocket

| Variable | YAML Key | Description | Default |
|----------|----------|-------------|---------|
| `UNIFI_WEBSOCKET_ENABLED` | `websocket_enabled` | Enable real-time WiFi event streaming for UniFi Network 10.x+. | `true` |
| `UNIFI_WEBSOCKET_BUFFER_SIZE` | `websocket_buffer_size` | Maximum events buffered between scheduled runs (`100`-`100000`). | `10000` |

## Cloudflare Integration

| Variable | YAML Key | Description | Default |
|----------|----------|-------------|---------|
| `UNIFI_CLOUDFLARE_API_TOKEN` | `cloudflare_api_token` | Scoped Cloudflare API token for WAF, DNS Analytics, and Tunnel status. | `None` |
| `UNIFI_CLOUDFLARE_ACCOUNT_ID` | `cloudflare_account_id` | Cloudflare account ID for tunnel queries (auto-discovered from zones if unset). | `None` |

## Logging & Health Check

| Variable | YAML Key | Description | Default |
|----------|----------|-------------|---------|
| `UNIFI_LOG_LEVEL` | `log_level` | Logging level: `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`. | `INFO` |
| `UNIFI_LOG_FORMAT` | `log_format` | Log output format: `json` or `text`. | `json` |
| `UNIFI_HEALTH_FILE` | - | Path to the container health status JSON file. | `/tmp/unifi-scanner-health` |

## CLI Commands, Exit Codes & Signals

```text
unifi-scanner [--test] [--run-once] [--version] [--help]
```

| Flag | Behavior |
|------|----------|
| *(none)* | Start persistent session and run on configured schedule (or once immediately if no schedule is set). |
| `--test` | Validate configuration, test controller and Integration API connectivity, and exit. |
| `--run-once` | Execute one collection, analysis, and delivery cycle, then exit. |
| `--version` | Print package version and exit. |

| Exit Code | Meaning |
|-----------|---------|
| `0` | Success |
| `1` | Configuration or delivery error |
| `2` | Connection error (controller unreachable) |
| `3` | Authentication error (invalid credentials or API key) |

- `SIGHUP`: Flags configuration for atomic reload before the next scheduled run.
- `SIGTERM` / `SIGINT`: Triggers graceful scheduler shutdown, session logout, and health-file cleanup.

## Docker Secrets & YAML Examples

Any `UNIFI_*` variable can be supplied via a file using `UNIFI_<NAME>_FILE` (trailing newlines stripped):

```yaml
environment:
  UNIFI_PASSWORD_FILE: /run/secrets/unifi_password.txt
  UNIFI_API_KEY_FILE: /run/secrets/unifi_api_key.txt
  UNIFI_SMTP_PASSWORD_FILE: /run/secrets/smtp_password.txt
```

Minimal YAML configuration (`CONFIG_PATH=/app/config.yaml`):

```yaml
host: 192.168.1.1
username: admin
password: your-password
api_key: your-v11-api-key
api_mode: auto
verify_ssl: false
schedule_preset: daily_8am
schedule_timezone: America/New_York
```
