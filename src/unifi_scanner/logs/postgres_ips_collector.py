"""PostgreSQL-based IPS threat collector for UniFi Network 11+ devices.

UniFi Network 11 migrated its local application database from MongoDB (port 27117)
to PostgreSQL (port 5434, database `unifi-network`, table `logs.system_log`).
This collector connects via SSH and queries `logs.system_log` for `THREAT%` rows.
"""

from __future__ import annotations

import contextlib
import json
import socket
from datetime import datetime, timezone
from typing import Any

import paramiko  # type: ignore[import-untyped]
import structlog

from unifi_scanner.utils.timestamps import normalize_timestamp

from .ssh_collector import (
    SSHCollectionError,
    WarningHostKeyPolicy,
    _FingerprintVerifyPolicy,
)

logger = structlog.get_logger(__name__)


class PostgresIPSCollector:
    """Collects IPS threat alerts from UniFi Network 11+ PostgreSQL via SSH."""

    POSTGRES_PORT = 5434
    POSTGRES_DB = "unifi-network"
    POSTGRES_USER = "unifi_network_admin"
    POSTGRES_TABLE = "logs.system_log"
    THREAT_KEY_PREFIX = "THREAT%"

    def __init__(
        self,
        host: str,
        username: str,
        password: str | None = None,
        timeout: float = 30.0,
        port: int = 22,
        host_key_fingerprint: str | None = None,
        key_path: str | None = None,
        key_passphrase: str | None = None,
        db_port: int = POSTGRES_PORT,
        db_name: str = POSTGRES_DB,
        db_user: str = POSTGRES_USER,
    ) -> None:
        self.host = host
        self.username = username
        self.password = password
        self.timeout = timeout
        self.port = port
        self.host_key_fingerprint = host_key_fingerprint
        self.key_path = key_path
        self.key_passphrase = key_passphrase
        self.db_port = int(db_port)
        self.db_name = db_name
        self.db_user = db_user

    def collect(
        self,
        since_timestamp: datetime | None = None,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        """Collect IPS threat alerts from PostgreSQL over SSH."""
        safe_limit = int(limit)
        if safe_limit < 1:
            raise ValueError(f"limit must be >= 1, got {limit}")

        logger.info(
            "postgres_ips_collection_starting",
            host=self.host,
            since=since_timestamp.isoformat() if since_timestamp else None,
            limit=safe_limit,
        )

        try:
            client = self._connect()
            try:
                raw_rows = self._query_alerts(client, since_timestamp, safe_limit)
                normalized: list[dict[str, Any]] = []
                for row in raw_rows:
                    try:
                        normalized.append(self._normalize_alert(row))
                    except Exception as item_err:
                        logger.warning(
                            "postgres_alert_normalize_failed",
                            error=str(item_err),
                        )

                logger.info(
                    "postgres_ips_collection_complete",
                    host=self.host,
                    count=len(normalized),
                )
                return normalized
            finally:
                client.close()
        except SSHCollectionError:
            raise
        except Exception as e:
            raise SSHCollectionError(
                message=f"PostgreSQL IPS collection failed: {e}",
                host=self.host,
                cause=e,
            ) from e

    def _connect(self) -> paramiko.SSHClient:
        """Establish SSH connection to the device."""
        client = paramiko.SSHClient()
        with contextlib.suppress(Exception):
            client.load_system_host_keys()

        if self.host_key_fingerprint:
            client.set_missing_host_key_policy(
                _FingerprintVerifyPolicy(self.host_key_fingerprint)
            )
        else:
            client.set_missing_host_key_policy(WarningHostKeyPolicy())

        try:
            if self.key_path:
                logger.debug(
                    "postgres_ssh_connecting_with_key",
                    host=self.host,
                    key_path=self.key_path,
                )
                client.connect(
                    hostname=self.host,
                    port=self.port,
                    username=self.username,
                    key_filename=self.key_path,
                    passphrase=self.key_passphrase,
                    timeout=self.timeout,
                    look_for_keys=False,
                    allow_agent=False,
                )
            else:
                client.connect(
                    hostname=self.host,
                    port=self.port,
                    username=self.username,
                    password=self.password,
                    timeout=self.timeout,
                    look_for_keys=False,
                    allow_agent=False,
                )
            logger.debug("postgres_ssh_connected", host=self.host)
            return client
        except paramiko.AuthenticationException as e:
            auth_method = "key" if self.key_path else "password"
            raise SSHCollectionError(
                message=f"SSH authentication failed ({auth_method})",
                host=self.host,
                cause=e,
            ) from e
        except Exception as e:
            raise SSHCollectionError(
                message=f"Failed to connect: {e}",
                host=self.host,
                cause=e,
            ) from e

    def _build_sql(
        self,
        since_timestamp: datetime | None,
        limit: int,
    ) -> str:
        """Build safe SQL query returning single-line JSON rows via row_to_json."""
        where_clauses = [f"key LIKE '{self.THREAT_KEY_PREFIX}'"]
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
            f"SELECT * FROM {self.POSTGRES_TABLE} "
            f"WHERE {where_sql} "
            "ORDER BY timestamp DESC "
            f"LIMIT {limit}"
            ") t;"
        )

    def _run_psql(
        self,
        client: paramiko.SSHClient,
        db_user: str,
        sql: str,
    ) -> tuple[int, str, str]:
        """Execute a psql query over SSH and return (exit_status, stdout, stderr)."""
        escaped_sql = sql.replace('"', '\\"')
        cmd = (
            "if ! command -v psql >/dev/null 2>&1; then "
            "echo 'PSQL_NOT_FOUND' >&2; exit 127; fi; "
            f'psql -p {self.db_port} -U {db_user} -d "{self.db_name}" '
            f'-t -A -c "{escaped_sql}"'
        )
        logger.debug("postgres_query", db_user=db_user, port=self.db_port)
        try:
            _, stdout, stderr = client.exec_command(cmd, timeout=self.timeout)
            channel = stdout.channel
            channel.settimeout(self.timeout)
            output = stdout.read().decode("utf-8", errors="replace")
            error_output = stderr.read().decode("utf-8", errors="replace")
            exit_status = channel.recv_exit_status()
            return exit_status, output, error_output
        except (TimeoutError, socket.timeout) as e:
            raise SSHCollectionError(
                message=f"PostgreSQL query timed out after {self.timeout}s",
                host=self.host,
                cause=e,
            ) from e

    def _query_alerts(
        self,
        client: paramiko.SSHClient,
        since_timestamp: datetime | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        """Query PostgreSQL logs.system_log for THREAT% rows."""
        sql = self._build_sql(since_timestamp, limit)
        exit_status, output, error_output = self._run_psql(client, self.db_user, sql)

        # Fallback to postgres superuser if unifi_network_admin role auth fails
        if (
            exit_status != 0
            and self.db_user != "postgres"
            and ("role" in error_output.lower() or "authentication" in error_output.lower())
        ):
            logger.debug("postgres_retrying_as_postgres_user")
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
                    "postgres_query_error",
                    exit_status=exit_status,
                    stderr=error_output[:500],
                )
            return []

        rows = self._parse_postgres_output(output)
        logger.debug("postgres_query_results", count=len(rows))
        return rows

    def _parse_postgres_output(self, output: str) -> list[dict[str, Any]]:
        """Parse single-line JSON rows emitted by psql -t -A (row_to_json)."""
        if not output.strip():
            return []

        rows: list[dict[str, Any]] = []
        for line in output.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, dict):
                    rows.append(parsed)
            except json.JSONDecodeError as e:
                logger.debug(
                    "postgres_json_parse_error",
                    error=str(e),
                    line=stripped[:200],
                )
        return rows

    def _normalize_alert(self, row: dict[str, Any]) -> dict[str, Any]:
        """Normalize a PostgreSQL logs.system_log row to an IPS alert dict."""
        raw_params = row.get("parameters")
        if isinstance(raw_params, str):
            try:
                raw_params = json.loads(raw_params)
            except json.JSONDecodeError:
                raw_params = {}
        params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}

        src_ip_data = params.get("SRC_IP") or params.get("SRC_CLIENT") or {}
        if not isinstance(src_ip_data, dict):
            src_ip_data = {}
        src_ip = str(
            src_ip_data.get("ip")
            or src_ip_data.get("target_id")
            or src_ip_data.get("name")
            or ""
        )

        dst_ip_data = params.get("DST_IP") or params.get("DST_CLIENT") or {}
        if not isinstance(dst_ip_data, dict):
            dst_ip_data = {}
        dst_ip = str(
            dst_ip_data.get("ip")
            or dst_ip_data.get("target_id")
            or dst_ip_data.get("name")
            or ""
        )

        device_data = params.get("DEVICE") or {}
        if not isinstance(device_data, dict):
            device_data = {}
        device_name = str(device_data.get("name") or "")
        device_model = str(device_data.get("model") or "")

        raw_ts = row.get("timestamp")
        if raw_ts is None:
            raw_ts = row.get("time")
        if raw_ts is not None:
            try:
                timestamp = normalize_timestamp(raw_ts)
            except (ValueError, TypeError, OverflowError, OSError):
                timestamp = datetime.now(timezone.utc)
        else:
            timestamp = datetime.now(timezone.utc)

        key = str(row.get("key") or "")
        inner_alert = params.get("inner_alert")
        if not isinstance(inner_alert, dict):
            inner_alert = {}

        raw_action = str(
            inner_alert.get("action")
            or params.get("ACTION")
            or ("blocked" if any(t in key.upper() for t in ("BLOCK", "DROP", "REJECT")) else "allowed")
        ).lower()

        raw_sev = row.get("severity")
        if raw_sev is None:
            raw_sev = inner_alert.get("severity") or params.get("SEVERITY") or "MEDIUM"
        if isinstance(raw_sev, int) and not isinstance(raw_sev, bool):
            severity_int = raw_sev if raw_sev in (1, 2, 3) else 2
            severity_str = {1: "HIGH", 2: "MEDIUM", 3: "LOW"}.get(severity_int, "MEDIUM")
        else:
            severity_str = str(raw_sev).upper()
            severity_map = {"HIGH": 1, "CRITICAL": 1, "SEVERE": 1, "MEDIUM": 2, "LOW": 3}
            severity_int = severity_map.get(severity_str, 2)

        signature = str(
            inner_alert.get("signature")
            or params.get("SIGNATURE")
            or params.get("signature")
            or (
                "Blocked Threat (signature details unavailable)"
                if raw_action in ("blocked", "drop", "reject")
                else "Detected Threat (signature details unavailable)"
            )
        )
        signature_id = int(
            inner_alert.get("signature_id") or params.get("signature_id") or 0
        )
        category_raw = str(
            inner_alert.get("category")
            or params.get("catname")
            or params.get("category")
            or raw_action
        )

        src_port = inner_alert.get("src_port") or params.get("SRC_PORT")
        dest_port = inner_alert.get("dest_port") or params.get("DST_PORT")
        proto = str(inner_alert.get("proto") or params.get("PROTO") or "")

        return {
            "_id": str(row.get("id") or row.get("_id") or ""),
            "timestamp": timestamp,
            "src_ip": src_ip,
            "dest_ip": dst_ip,
            "severity": severity_int,
            "severity_str": severity_str,
            "device_name": device_name,
            "device_model": device_model,
            "site_id": str(row.get("site_id") or ""),
            "key": key,
            "signature": signature,
            "signature_id": signature_id,
            "category_raw": category_raw,
            "action": raw_action,
            "proto": proto,
            "src_port": int(src_port) if isinstance(src_port, (int, str)) and str(src_port).isdigit() else None,
            "dest_port": int(dest_port) if isinstance(dest_port, (int, str)) and str(dest_port).isdigit() else None,
        }
