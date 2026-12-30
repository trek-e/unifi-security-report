"""PostgreSQL-based system and device event collector for UniFi Network 11+ devices.

UniFi Network 11 stores device connectivity, uplink negotiation, PoE recovery,
WAN transition, and wireless radar/channel events in PostgreSQL `logs.system_log`.
This collector reuses the SSH + psql transport from PostgresIPSCollector to
collect operational events as normalized LogEntry objects.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import structlog

from unifi_scanner.models import LogEntry, LogSource
from unifi_scanner.utils.timestamps import normalize_timestamp

from .postgres_ips_collector import PostgresIPSCollector
from .ssh_collector import SSHCollectionError

logger = structlog.get_logger(__name__)

SYSTEM_EVENT_KEYS: tuple[str, ...] = (
    "DEVICE_UNREACHABLE",
    "DEVICE_UNREACHABLE_WITH_DOWNLINKS_V2",
    "DEVICE_RECONNECTED",
    "NEGOTIATED_LOW_UPLINK_PORT_SPEED",
    "POWER_SUPERVISOR_POWER_CYCLE_TRIGGERED_DEVICE",
    "NETWORK_WAN_FAILED_2",
    "NETWORK_WAN_FAILED_TEMPORARY_2",
    "NETWORK_WAN_FAILED_MULTIPLE_TIMES_2",
    "NETWORK_WAN_RESTORED_2",
    "ISP_HIGH_LATENCY_2",
    "ISP_PACKET_LOSS_2",
    "AP_DETECTED_RADAR_V2",
    "AP_CHANGED_CHANNELS",
    "FIRMWARE_UPDATED_V2",
    "NETWORK_UPDATED",
)


def _as_dict(value: Any) -> dict[str, Any]:
    """Return dict if value is a dict, else empty dict."""
    return value if isinstance(value, dict) else {}


def _extract_device_info(block: dict[str, Any]) -> tuple[str | None, str | None]:
    """Extract (device_name, device_mac) from a UniFi system_log parameter object."""
    name = block.get("name")
    mac = block.get("target_id") or block.get("mac")
    return (str(name) if name else None, str(mac) if mac else None)


class PostgresSystemLogCollector(PostgresIPSCollector):
    """Collects non-threat operational events from UniFi Network 11+ PostgreSQL."""

    def collect_entries(
        self,
        since_timestamp: datetime | None = None,
        limit: int = 1000,
    ) -> list[LogEntry]:
        """Collect system and device operational events as LogEntry objects."""
        safe_limit = int(limit)
        if safe_limit < 1:
            raise ValueError(f"limit must be >= 1, got {limit}")

        logger.info(
            "postgres_system_collection_starting",
            host=self.host,
            since=since_timestamp.isoformat() if since_timestamp else None,
            limit=safe_limit,
        )

        try:
            client = self._connect()
            try:
                sql = self._build_system_sql(since_timestamp, safe_limit)
                exit_status, output, error_output = self._run_psql(client, self.db_user, sql)

                if (
                    exit_status != 0
                    and self.db_user != "postgres"
                    and ("role" in error_output.lower() or "authentication" in error_output.lower())
                ):
                    logger.debug("postgres_system_retrying_as_postgres_user")
                    exit_status, output, error_output = self._run_psql(client, "postgres", sql)

                if exit_status != 0:
                    if "PSQL_NOT_FOUND" in error_output or "could not connect" in error_output.lower():
                        logger.warning(
                            "postgres_unavailable",
                            exit_status=exit_status,
                            stderr=error_output[:500],
                        )
                    else:
                        logger.warning(
                            "postgres_system_query_error",
                            exit_status=exit_status,
                            stderr=error_output[:500],
                        )
                    return []

                rows = self._parse_postgres_output(output)
                entries: list[LogEntry] = []
                for row in rows:
                    try:
                        entries.append(self._to_log_entry(row))
                    except Exception as item_err:
                        logger.warning(
                            "postgres_system_row_parse_failed",
                            error=str(item_err),
                        )

                logger.info(
                    "postgres_system_collection_complete",
                    host=self.host,
                    count=len(entries),
                )
                return entries
            finally:
                client.close()
        except SSHCollectionError:
            raise
        except Exception as e:
            raise SSHCollectionError(
                message=f"PostgreSQL system log collection failed: {e}",
                host=self.host,
                cause=e,
            ) from e

    def _build_system_sql(
        self,
        since_timestamp: datetime | None,
        limit: int,
    ) -> str:
        """Build safe SQL query for operational keys in logs.system_log."""
        quoted_keys = ", ".join(f"'{k}'" for k in SYSTEM_EVENT_KEYS)
        where_clauses = [f"key IN ({quoted_keys})"]
        if since_timestamp is not None:
            since_utc = (
                since_timestamp.replace(tzinfo=timezone.utc)
                if since_timestamp.tzinfo is None
                else since_timestamp.astimezone(timezone.utc)
            )
            since_ms = int(since_utc.timestamp() * 1000)
            where_clauses.append(f"timestamp >= {since_ms}")

        where_sql = " AND ".join(where_clauses)
        return (
            "SELECT row_to_json(t) FROM ("
            "SELECT id, key, timestamp, severity, parameters "
            f"FROM {self.POSTGRES_TABLE} "
            f"WHERE {where_sql} "
            "ORDER BY timestamp DESC "
            f"LIMIT {limit}"
            ") t;"
        )

    def _to_log_entry(self, row: dict[str, Any]) -> LogEntry:
        """Convert a PostgreSQL logs.system_log row into a normalized LogEntry."""
        key = str(row.get("key") or "UNKNOWN")

        raw_params = row.get("parameters")
        if isinstance(raw_params, str):
            try:
                raw_params = json.loads(raw_params)
            except json.JSONDecodeError:
                raw_params = {}
        params = _as_dict(raw_params)

        raw_ts = row.get("timestamp")
        if raw_ts is not None:
            try:
                timestamp = normalize_timestamp(raw_ts)
            except (ValueError, TypeError, OverflowError, OSError):
                timestamp = datetime.now(timezone.utc)
        else:
            timestamp = datetime.now(timezone.utc)

        device = _as_dict(params.get("DEVICE"))
        connected_device = _as_dict(params.get("CONNECTED_DEVICE"))
        device_with_port = _as_dict(params.get("DEVICE_WITH_PORT"))
        uplink = _as_dict(params.get("UPLINK"))
        duration = _as_dict(params.get("DURATION"))
        power_device = _as_dict(params.get("DEVICE_POWER"))
        port_info = _as_dict(params.get("PORT")) or _as_dict(params.get("OUTLET"))

        device_name, device_mac = _extract_device_info(device)

        if key == "NEGOTIATED_LOW_UPLINK_PORT_SPEED":
            conn_name, conn_mac = _extract_device_info(connected_device)
            switch_port_name = device_with_port.get("name") or device_name
            if not switch_port_name and port_info.get("name") and device_name:
                switch_port_name = f"{device_name} Port {port_info['name']}"
            if conn_name or conn_mac:
                device_name = conn_name or switch_port_name
                device_mac = conn_mac or device_mac
            target_label = device_name or device_mac or "Device"
            if switch_port_name and switch_port_name != target_label:
                message = f"{target_label} negotiated a low uplink speed on {switch_port_name}"
            else:
                message = f"{target_label} negotiated a low uplink port speed"

        elif key in ("DEVICE_UNREACHABLE", "DEVICE_UNREACHABLE_WITH_DOWNLINKS_V2"):
            target_label = device_name or device_mac or "Device"
            uplink_name = uplink.get("name")
            uplink_port = uplink.get("port")
            if uplink_name and uplink_port:
                message = f"{target_label} became unreachable (uplink: {uplink_name} Port {uplink_port})"
            elif uplink_name:
                message = f"{target_label} became unreachable (uplink: {uplink_name})"
            else:
                message = f"{target_label} became unreachable"

        elif key == "DEVICE_RECONNECTED":
            target_label = device_name or device_mac or "Device"
            dur_name = duration.get("name")
            if dur_name:
                message = f"{target_label} reconnected after {dur_name}"
            else:
                message = f"{target_label} reconnected"

        elif key == "POWER_SUPERVISOR_POWER_CYCLE_TRIGGERED_DEVICE":
            target_label = device_name or device_mac or "Device"
            power_name = power_device.get("name")
            port_name = port_info.get("name")
            location = " ".join(str(x) for x in (power_name, port_name) if x)
            if location:
                message = f"Auto-recovery PoE power-cycled {target_label} on {location}"
            else:
                message = f"Auto-recovery PoE power-cycled {target_label}"

        elif key == "AP_DETECTED_RADAR_V2":
            target_label = device_name or device_mac or "AP"
            message = f"Radar detected on {target_label}"

        elif key == "AP_CHANGED_CHANNELS":
            target_label = device_name or device_mac or "AP"
            message = f"{target_label} changed wireless channel"

        elif key.startswith("NETWORK_WAN_"):
            target_label = device_name or "Gateway"
            if "RESTORED" in key:
                message = f"WAN connection restored on {target_label}"
            else:
                message = f"WAN connection failure on {target_label} ({key})"

        elif key.startswith("ISP_"):
            target_label = device_name or "Gateway"
            if "LATENCY" in key:
                message = f"High ISP latency detected on {target_label}"
            else:
                message = f"ISP packet loss detected on {target_label}"

        else:
            target_label = device_name or device_mac or "System"
            message = f"{key}: {target_label}"

        return LogEntry(
            timestamp=timestamp,
            source=LogSource.SSH,
            device_mac=device_mac,
            device_name=device_name,
            event_type=key,
            message=message,
            raw_data={
                "parameters": params,
                "severity": row.get("severity"),
                "id": row.get("id"),
            },
            metadata={
                "source_type": "postgresql",
                "system_log_id": row.get("id"),
            },
        )
