"""PostgreSQL-based system and device event collector for UniFi Network 11+ devices.

UniFi Network 11 stores device connectivity, uplink negotiation, PoE recovery,
WAN transition, and wireless radar/channel events in PostgreSQL `logs.system_log`.
This collector serves as an SSH + psql fallback when the UniFi v2 HTTP
`system-log/all` API is unavailable.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import structlog

from unifi_scanner.models import LogEntry, LogSource

from .postgres_ips_collector import PostgresIPSCollector
from .ssh_collector import SSHCollectionError
from .system_log_normalizer import SYSTEM_EVENT_KEYS, normalize_system_log_entry

logger = structlog.get_logger(__name__)

__all__ = ["PostgresSystemLogCollector", "SYSTEM_EVENT_KEYS"]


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
        return normalize_system_log_entry(row, source=LogSource.SSH)
