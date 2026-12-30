"""API-based log collector for UniFi controllers.

Wraps UnifiClient methods to retrieve events and alarms,
parsing them into LogEntry objects.
"""

from datetime import datetime, timedelta, timezone
import math
from typing import List, Optional

import structlog

from unifi_scanner.api import UnifiClient
from unifi_scanner.api.exceptions import UnifiAPIError
from unifi_scanner.models import LogEntry
from unifi_scanner.utils.timestamps import normalize_timestamp

from .parser import LogParser

logger = structlog.get_logger(__name__)


class APICollectionError(Exception):
    """Raised when API log collection fails."""

    def __init__(
        self,
        message: str,
        cause: Optional[Exception] = None,
    ) -> None:
        self.message = message
        self.cause = cause
        super().__init__(message)


class APILogCollector:
    """Collects logs from UniFi controller via API.

    Wraps UnifiClient.get_events() and get_alarms() methods,
    parsing results into LogEntry objects.

    Example:
        >>> with UnifiClient(settings) as client:
        ...     site = client.select_site()
        ...     collector = APILogCollector(client, site)
        ...     entries = collector.collect()
    """

    def __init__(
        self,
        client: UnifiClient,
        site: str,
        history_hours: int = 720,
        since_timestamp: Optional[datetime] = None,
    ) -> None:
        """Initialize API log collector.

        Args:
            client: Connected UnifiClient instance.
            site: Site name to collect logs from.
            history_hours: Hours of history to retrieve (default 720 = 30 days).
            since_timestamp: Only include events newer than this timestamp (UTC).
                The UniFi API doesn't support timestamp filtering, so this is
                applied client-side after fetching events.
        """
        self.client = client
        self.site = site
        self.history_hours = history_hours
        self.since_timestamp = since_timestamp
        self._parser = LogParser()
        self.raw_ips_events: list[dict] = []

    def collect(
        self,
        include_events: bool = True,
        include_alarms: bool = True,
        include_ips_events: bool = True,
    ) -> List[LogEntry]:
        """Collect logs from the API.

        Retrieves events, alarms, and IPS events and parses into LogEntry objects.

        Args:
            include_events: Include event logs (default True).
            include_alarms: Include alarms (default True).
            include_ips_events: Include IDS/IPS security events (default True).

        Returns:
            List of LogEntry objects from API.

        Raises:
            APICollectionError: API request failed.
        """
        entries: List[LogEntry] = []
        self.raw_ips_events = []

        since_utc: Optional[datetime] = None
        if self.since_timestamp is not None:
            since_utc = (
                self.since_timestamp.replace(tzinfo=timezone.utc)
                if self.since_timestamp.tzinfo is None
                else self.since_timestamp.astimezone(timezone.utc)
            )

        effective_history_hours = self.history_hours
        if since_utc is not None:
            elapsed_hours = math.ceil(
                max(0.0, (datetime.now(timezone.utc) - since_utc).total_seconds()) / 3600.0
            )
            effective_history_hours = min(self.history_hours, max(1, elapsed_hours + 1))

        logger.info(
            "api_collection_starting",
            site=self.site,
            history_hours=effective_history_hours,
            include_events=include_events,
            include_alarms=include_alarms,
            include_ips_events=include_ips_events,
        )

        try:
            if include_events:
                try:
                    events = self.client.get_events(
                        site=self.site,
                        history_hours=effective_history_hours,
                    )
                except UnifiAPIError as e:
                    if (
                        getattr(e, "status_code", None) == 404
                        or "Endpoint not found" in str(e)
                        or "404" in str(e)
                    ):
                        logger.info(
                            "api_events_endpoint_unavailable",
                            site=self.site,
                            error=str(e),
                        )
                        events = []
                    else:
                        raise

                parsed_events = self._parser.parse_api_events(events)
                entries.extend(parsed_events)
                # Log at INFO if no events found to help diagnose issues
                if len(events) == 0:
                    logger.info(
                        "api_events_empty",
                        site=self.site,
                        history_hours=effective_history_hours,
                        hint="Controller may have no events, or API endpoint may differ",
                    )
                else:
                    logger.debug(
                        "api_events_collected",
                        raw_count=len(events),
                        parsed_count=len(parsed_events),
                    )

            if include_alarms:
                alarms = self.client.get_alarms(site=self.site)
                parsed_alarms = self._parser.parse_api_events(alarms)
                entries.extend(parsed_alarms)
                logger.debug(
                    "api_alarms_collected",
                    raw_count=len(alarms),
                    parsed_count=len(parsed_alarms),
                )

        except Exception as e:
            raise APICollectionError(
                message=f"API collection failed: {e}",
                cause=e,
            ) from e

        if include_ips_events:
            # Isolate optional IPS endpoint so 404/unsupported controllers don't discard events/alarms
            try:
                import time

                end_ms = int(time.time() * 1000)
                if since_utc is not None:
                    start_ms = max(0, int((since_utc - timedelta(minutes=5)).timestamp() * 1000))
                else:
                    start_ms = end_ms - (effective_history_hours * 60 * 60 * 1000)

                ips_events = self.client.get_ips_events(
                    site=self.site,
                    start=start_ms,
                    end=end_ms,
                )
                if since_utc is not None:
                    ips_cutoff = since_utc - timedelta(minutes=5)
                    filtered_raw_ips = []
                    for ev in ips_events:
                        raw_ts = ev.get("timestamp") if isinstance(ev, dict) else None
                        if raw_ts is None and isinstance(ev, dict):
                            raw_ts = ev.get("time")
                        if raw_ts is None:
                            filtered_raw_ips.append(ev)
                            continue
                        try:
                            if normalize_timestamp(raw_ts) > ips_cutoff:
                                filtered_raw_ips.append(ev)
                        except (ValueError, TypeError, OverflowError, OSError):
                            filtered_raw_ips.append(ev)
                    ips_events = filtered_raw_ips

                self.raw_ips_events = ips_events
                parsed_ips = self._parser.parse_api_events(ips_events)
                entries.extend(parsed_ips)
                logger.info(
                    "api_ips_events_collected",
                    raw_count=len(ips_events),
                    parsed_count=len(parsed_ips),
                )
            except Exception as e:
                logger.warning("api_ips_events_skipped", site=self.site, error=str(e))

        # Filter by since_timestamp if provided (client-side filtering)
        # UniFi API doesn't support timestamp filtering on events endpoint
        if since_utc is not None:
            unfiltered_count = len(entries)
            # Apply 5-minute clock skew tolerance (STATE-07)
            effective_cutoff = since_utc - timedelta(minutes=5)
            entries = [e for e in entries if e.timestamp > effective_cutoff]
            logger.debug(
                "api_entries_filtered",
                before_filter=unfiltered_count,
                after_filter=len(entries),
                since=since_utc.isoformat(),
                effective_cutoff=effective_cutoff.isoformat(),
            )

        logger.info(
            "api_collection_complete",
            site=self.site,
            total_entries=len(entries),
        )
        return entries
