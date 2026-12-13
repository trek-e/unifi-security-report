# How to install locally

This guide shows you how to install and run UniFi Security Report directly on a host using Python and `pip`.

## Prerequisites

- Python 3.9 or higher.
- `pip` installed.

## Step 1: Clone and Install in a Virtual Environment

```bash
git clone https://github.com/trek-e/unifi-security-report.git
cd unifi-security-report
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

## Step 2: Verify Configuration and Connection

- **If connecting with local admin credentials**:

```bash
UNIFI_HOST=192.168.1.1 \
UNIFI_USERNAME=admin \
UNIFI_PASSWORD=your-password \
UNIFI_VERIFY_SSL=false \
unifi-scanner --test
```

- **If connecting to UniFi Network 11+ with an Integration API key** (see [How to connect to UniFi Network 11 with an API key](unifi-v11-api.md)):

```bash
UNIFI_HOST=192.168.1.1 \
UNIFI_API_KEY=your-v11-api-key \
UNIFI_API_MODE=integration \
UNIFI_VERIFY_SSL=false \
unifi-scanner --test
```

## Step 3: Run a One-Shot Report

Execute a single report cycle and write output to `./reports`:

```bash
UNIFI_HOST=192.168.1.1 \
UNIFI_USERNAME=admin \
UNIFI_PASSWORD=your-password \
UNIFI_VERIFY_SSL=false \
UNIFI_FILE_ENABLED=true \
UNIFI_FILE_OUTPUT_DIR=./reports \
unifi-scanner --run-once
```

To run as a persistent scheduled service instead, set `UNIFI_SCHEDULE_PRESET` or `UNIFI_SCHEDULE_CRON` and omit `--run-once`. See the [Configuration Reference](../reference/configuration.md) for all CLI flags, exit codes, and settings.
