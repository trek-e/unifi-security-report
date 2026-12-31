# How to connect to UniFi Network 11 with an API key

This guide shows you how to configure UniFi Security Report to use the official UniFi Network Integration API (`X-API-Key`) for UniFi Network 11.x+, either against a local console or remotely through the UniFi Cloud Connector.

## Obtain an API Key

1. **Local console**: Sign in to your UniFi OS console, open **Network → Settings → Control Plane → Integrations** (or **Integrations**), and select **Create New API Key**.
2. **Remote (Cloud Connector)**: Sign in to [unifi.ui.com](https://unifi.ui.com), open **Settings → API Keys**, and select **Create New API Key** (Personal or Organization key).
3. Store the key immediately; it is displayed only once.

For why hybrid mode differs from integration-only mode, see [About the Architecture](../explanation/architecture.md).

## Choose a Connection Mode

### Option A: Local Console in Hybrid Mode (Recommended)

Hybrid mode (`UNIFI_API_MODE=auto`) combines the official v11 Integration API (device telemetry, pending devices, zone-based firewall posture) with the local session/WebSocket API (UniFi 11+ v2 `system-log/all` operational/security events, `/stat/device` temperatures and uplink speeds, and WebSocket WiFi frames, with PostgreSQL over SSH as fallback):

```bash
export UNIFI_HOST="192.168.1.1"
export UNIFI_USERNAME="admin"
export UNIFI_PASSWORD="your-local-admin-password"
export UNIFI_API_KEY="your-v11-api-key"
export UNIFI_API_MODE="auto"
```

### Option B: Local Console in Integration-Only Mode

If you want to authenticate exclusively with an API key (no local admin username/password):

```bash
export UNIFI_HOST="192.168.1.1"
export UNIFI_API_KEY="your-v11-api-key"
export UNIFI_API_MODE="integration"
```

### Option C: Remote via UniFi Cloud Connector

If the scanner runs outside your LAN, set `UNIFI_CONSOLE_ID` alongside `UNIFI_API_KEY` to proxy requests through `https://api.ui.com` (requires console firmware `>= 5.0.3`, subject to 100 requests/minute per console):

```bash
export UNIFI_CONSOLE_ID="your-console-id"
export UNIFI_API_KEY="your-v11-api-key"
export UNIFI_API_MODE="integration"
```

### Option D: Docker Secret

To avoid storing the API key in `.env`, mount a secret file and set `UNIFI_API_KEY_FILE`:

```bash
printf '%s\n' 'your-v11-api-key' > secrets/unifi_api_key.txt
```

```bash
UNIFI_API_KEY_FILE=/run/secrets/unifi_api_key.txt
```

## Verify the Connection

Run the connection test:

```bash
unifi-scanner --test
```

Confirm the output includes the detected UniFi Network version:

```text
Integration API v1: OK (UniFi Network 11.0.104)
Integration Site:   Default
Configuration and connection: OK
```

Refer to the [Configuration Reference](../reference/configuration.md) for all API, port, and SSL options.
