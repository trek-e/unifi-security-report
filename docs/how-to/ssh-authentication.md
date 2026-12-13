# How to configure SSH for IPS data collection

This guide shows you how to configure SSH key-based authentication and host-key fingerprint verification for log and database IPS collection (PostgreSQL on UniFi Network 11+, MongoDB on UniFi Network `<= 10.x`). See [About IPS/IDS Data Collection](../explanation/ips-collection.md) for why SSH fallback is used.

## Step 1: Generate an SSH Key Pair

On the host running the scanner:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/unifi_key
```

## Step 2: Install the Public Key on the UniFi Device

Copy the `.pub` file to `root@<controller-ip>:~/.ssh/authorized_keys`:

```bash
cat ~/.ssh/unifi_key.pub | ssh root@192.168.1.1 "cat >> ~/.ssh/authorized_keys"
```

## Step 3: Capture the SSH Host Key Fingerprint (Recommended)

Retrieve the SHA-256 fingerprint of your UniFi device so strict host-key verification can reject MITM connections:

```bash
ssh-keyscan -t ed25519 192.168.1.1 2>/dev/null | ssh-keygen -lf -
```

Copy the `SHA256:...` token from the output.

## Step 4: Configure the Scanner

- **Using environment variables**:

```bash
export UNIFI_SSH_ENABLED="true"
export UNIFI_SSH_KEY_PATH="~/.ssh/unifi_key"
export UNIFI_SSH_HOST_KEY_FINGERPRINT="SHA256:your-fingerprint-here"
```

- **Using YAML (`CONFIG_PATH`)**:

```yaml
ssh_enabled: true
ssh_key_path: "/path/to/unifi_key"
ssh_host_key_fingerprint: "SHA256:your-fingerprint-here"
```

## Verify SSH Collection

Run a single cycle with debug logging:

```bash
UNIFI_LOG_LEVEL=DEBUG unifi-scanner --run-once
```

Check the output for `ssh_host_key_verified` and `postgres_ips_collection_complete` (port `5434` on UniFi Network 11+) or `mongo_ips_collection_complete` (port `27117` on UniFi Network `<= 10.x`). See the [Configuration Reference](../reference/configuration.md) for all SSH options.
