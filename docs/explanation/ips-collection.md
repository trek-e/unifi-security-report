# About IPS/IDS Data Collection

Monitoring Intrusion Detection (IDS) and Intrusion Prevention (IPS) events on UniFi hardware presents a long-standing API gap that has evolved significantly between UniFi Network 10.x and UniFi Network 11.x.

## Why the REST API Is Often Insufficient

While the UniFi Network web interface displays rich threat alerts, the underlying controller REST endpoints (`stat/ips/event`) vary by firmware and frequently omit blocked threat details or return empty results on certain UDM-class devices. Even the official UniFi Network API v11.0.104 does not expose IPS/IDS alerts or Insights Flow logs.

## The Historical Workaround: MongoDB over SSH (UniFi Network <= 10.x)

On UniFi Network 10.x and earlier, the controller stored blocked threat records locally in MongoDB (`ace.alert` with key `THREAT_BLOCKED_V3` on port `27117`). When the REST API returned no IPS events, the scanner could connect over SSH and query MongoDB directly via `mongo` or `mongosh`.

This workaround carried inherent trade-offs: MongoDB stored core facts (source IP, destination IP, timestamp, and severity) but did not store Suricata signature names or categories, which the UniFi UI enriched separately from encrypted rule databases. It also required SSH access and key-based authentication on the gateway.

## What Changed in UniFi Network 11 (PostgreSQL Migration)

UniFi Network 11 replaced the controller's MongoDB backend with **PostgreSQL** (port `5434`, database `unifi-network`, table `logs.system_log`) and removed the local `mongo` service on port `27117`. Threat records are now stored as `THREAT%` rows with a `parameters` JSONB column.

To keep IPS reporting working across both generations:

- When an Integration API key is configured, the scanner checks `GET /v1/info` to detect the controller's major version, routing UniFi Network `11+` to `PostgresIPSCollector` and `<= 10.x` to `MongoIPSCollector`.
- When no Integration API key is configured, the scanner tries PostgreSQL first and falls back to MongoDB if needed.

SSH database querying remains a pragmatic workaround until Ubiquiti exposes native IPS/IDS threat endpoints in the official Integration API.

For setup instructions, see [How to configure SSH for IPS data collection](../how-to/ssh-authentication.md); for all SSH variables, see the [Configuration Reference](../reference/configuration.md).
