# Your First Security Report

In this tutorial, we will deploy UniFi Security Report with Docker Compose, verify the connection to a UniFi Controller, and generate our first HTML security report.

## Prerequisites

- Docker and Docker Compose installed.
- A UniFi Controller (UDM, UCG, Cloud Key, or self-hosted) reachable on your network.
- A local admin username and password on that controller.

## Step 1: Create the Project Directory and Secret File

Create a working directory with `secrets/` and `reports/` subdirectories:

```bash
mkdir -p unifi-report-tutorial/secrets unifi-report-tutorial/reports
cd unifi-report-tutorial
```

Save your UniFi local admin password into `secrets/unifi_password.txt` (replace `your-admin-password` with your actual password):

```bash
printf '%s\n' 'your-admin-password' > secrets/unifi_password.txt
chmod 600 secrets/unifi_password.txt
```

Notice we store the password in a separate file rather than plaintext `.env` so Docker can mount it as a secret.

## Step 2: Write `.env` and `docker-compose.yml`

Create `.env` pointing to your controller and enabling file output in `/app/reports`:

```bash
cat > .env << 'ENVEOF'
UNIFI_HOST=192.168.1.1
UNIFI_USERNAME=admin
UNIFI_PASSWORD_FILE=/run/secrets/unifi_password.txt
UNIFI_VERIFY_SSL=false
UNIFI_FILE_ENABLED=true
UNIFI_FILE_OUTPUT_DIR=/app/reports
ENVEOF
```

We set `UNIFI_VERIFY_SSL=false` here because most local UniFi controllers use a self-signed certificate ([Configuration Reference](../reference/configuration.md)).

Create `docker-compose.yml`:

```yaml
services:
  unifi-scanner:
    image: ghcr.io/trek-e/unifi-security-report:latest
    env_file: .env
    volumes:
      - ./secrets:/run/secrets:ro
      - ./reports:/app/reports
```

## Step 3: Verify the Connection

Run the built-in `--test` command to confirm the container can reach and authenticate with your controller:

```bash
docker compose run --rm unifi-scanner --test
```

You should see output ending with:

```text
Site: default
Configuration and connection: OK
```

## Step 4: Generate Your First Report

Run a single report cycle immediately using `--run-once`:

```bash
docker compose run --rm unifi-scanner --run-once
```

Check the `reports/` directory:

```bash
ls -la ./reports
```

You will see an HTML report, a plain-text report, and a `.last_run.json` state file:

```text
.last_run.json
unifi-report-2026-12-12-2015.html
unifi-report-2026-12-12-2015.txt
```

Open the `.html` file in a web browser to inspect your security summary, executive counts, and remediation steps.

## Next Steps

You now have a working UniFi Security Report setup. From here, you can:

- Run on a daily schedule with [How to run with Docker Compose](../how-to/docker-setup.md).
- Connect using a UniFi Network 11 API key with [How to connect to UniFi Network 11 with an API key](../how-to/unifi-v11-api.md).
- Read [About the Architecture](../explanation/architecture.md) to see how log collection and analysis work together.
