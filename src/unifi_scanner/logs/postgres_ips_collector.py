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

from unifi_scanner.utils.crypto import PQC_SSH_DISABLED_ALGORITHMS
from unifi_scanner.utils.timestamps import normalize_timestamp

from .ssh_collector import (
    SSHCollectionError,
    WarningHostKeyPolicy,
    _FingerprintVerifyPolicy,
)
from .system_log_normalizer import normalize_threat_alert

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
                    disabled_algorithms=PQC_SSH_DISABLED_ALGORITHMS,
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
                    disabled_algorithms=PQC_SSH_DISABLED_ALGORITHMS,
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
        return normalize_threat_alert(row)
