# How to run with Docker Compose

This guide shows you how to deploy UniFi Security Report as a scheduled service using Docker Compose.

## Prerequisites

- Docker and Docker Compose installed.
- Reachable UniFi Controller (or UniFi Cloud Connector console ID + API key).
- (Optional) An SMTP server for email delivery.

## Step 1: Create Secret Files

Store sensitive credentials as individual files in `secrets/` so they are mounted read-only into `/run/secrets`:

```bash
mkdir -p secrets reports
printf '%s\n' 'your-unifi-password' > secrets/unifi_password.txt
printf '%s\n' 'your-smtp-password' > secrets/smtp_password.txt
```

If you are connecting to UniFi Network 11.x+ with an Integration API key, also create `secrets/unifi_api_key.txt`:

```bash
printf '%s\n' 'your-v11-api-key' > secrets/unifi_api_key.txt
```

## Step 2: Configure `.env`

Create `.env` in the same directory as `docker-compose.yml`:

```bash
cat > .env << 'ENVEOF'
UNIFI_HOST=192.168.1.1
UNIFI_USERNAME=admin
UNIFI_PASSWORD_FILE=/run/secrets/unifi_password.txt
UNIFI_VERIFY_SSL=false
UNIFI_SCHEDULE_PRESET=daily_8am
UNIFI_SCHEDULE_TIMEZONE=America/New_York
UNIFI_FILE_ENABLED=true
UNIFI_FILE_OUTPUT_DIR=/app/reports
ENVEOF
```

- **If using UniFi Network 11 API key**: add `UNIFI_API_KEY_FILE=/run/secrets/unifi_api_key.txt` and `UNIFI_API_MODE=auto` (see [How to connect to UniFi Network 11 with an API key](unifi-v11-api.md)).
- **If using email delivery**: add `UNIFI_EMAIL_ENABLED=true`, `UNIFI_SMTP_HOST`, `UNIFI_SMTP_USER`, `UNIFI_SMTP_PASSWORD_FILE=/run/secrets/smtp_password.txt`, `UNIFI_EMAIL_FROM`, and `UNIFI_EMAIL_RECIPIENTS`.
- **If your controller uses a trusted CA certificate**: omit `UNIFI_VERIFY_SSL=false` (defaults to `true`).

## Step 3: Create `docker-compose.yml` and Start

```yaml
services:
  unifi-scanner:
    image: ghcr.io/trek-e/unifi-security-report:latest
    restart: unless-stopped
    env_file: .env
    volumes:
      - ./secrets:/run/secrets:ro
      - ./reports:/app/reports
```

Start the service in detached mode:

```bash
docker compose up -d
```

## Verify the Deployment

Check container logs:

```bash
docker compose logs -f
```

Look for startup confirmation:

```text
connected device_type=udm_pro base_url=https://192.168.1.1:443 api_prefix=/proxy/network
service_starting schedule_preset=daily_8am timezone=America/New_York
```

To check container health status:

```bash
docker inspect --format '{{.State.Health.Status}}' $(docker compose ps -q unifi-scanner)
```

For all available environment variables and schedule presets, see the [Configuration Reference](../reference/configuration.md).
