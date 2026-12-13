"""IPS event models for normalized UniFi IPS/IDS data.

Provides pydantic models for processing IPS events from the UniFi API,
including signature parsing and action classification.
"""

from datetime import datetime, timezone
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, computed_field

from .signature_parser import is_action_blocked, parse_signature_category
from unifi_scanner.utils.timestamps import normalize_timestamp

# Cybersecure (Proofpoint ET PRO) signature ID range
# ET PRO signatures are in the 2800000-2899999 range
ET_PRO_SID_MIN = 2800000
ET_PRO_SID_MAX = 2899999


class IPSEvent(BaseModel):
    """Normalized IPS/IDS event from UniFi API.

    Captures all relevant fields from UniFi IPS events with parsed
    signature categories and action classification.
    """

    model_config = ConfigDict(
        from_attributes=True,
        json_encoders={
            datetime: lambda v: v.isoformat(),
        },
    )

    # Core identifiers
    id: str = Field(..., description="Unique identifier from UniFi API")
    timestamp: datetime = Field(..., description="When the event occurred")

    # Network details
    src_ip: str = Field(..., description="Source IP address")
    src_port: Optional[int] = Field(default=None, description="Source port")
    dest_ip: str = Field(..., description="Destination IP address")
    dest_port: Optional[int] = Field(default=None, description="Destination port")
    proto: str = Field(..., description="Protocol (TCP, UDP, ICMP)")

    # Signature details
    signature: str = Field(..., description="Full signature string")
    signature_id: int = Field(..., description="Numeric signature ID")
    category_raw: str = Field(..., description="Raw category from API")
    severity: int = Field(..., description="Severity level (1=high, 2=medium, 3=low)")
    action: str = Field(..., description="Action taken (blocked, allowed, etc.)")

    # Computed fields from parsing
    category_friendly: str = Field(
        default="", description="Human-friendly category name"
    )
    is_blocked: bool = Field(
        default=False, description="Whether the threat was blocked"
    )

    @computed_field
    @property
    def is_cybersecure(self) -> bool:
        """True if detected by Cybersecure (Proofpoint ET PRO) signature.

        Cybersecure uses Proofpoint's ET PRO ruleset which has signatures
        in the 2800000-2899999 SID range. This allows identification of
        threats detected by enhanced commercial signatures vs free ET Open.
        """
        return ET_PRO_SID_MIN <= self.signature_id <= ET_PRO_SID_MAX

    @classmethod
    def from_api_event(cls, event: dict[str, Any]) -> "IPSEvent":
        """Factory for creating IPSEvent from raw UniFi API response.

        Handles both nested inner_alert structure and flat structure.

        Args:
            event: Raw event dictionary from UniFi IPS API

        Returns:
            IPSEvent instance with parsed fields
        """
        # Handle nested alert structure - check for inner_alert first
        alert = event.get("inner_alert") or event

        # Extract signature info from the appropriate location
        signature = alert.get("signature", "")
        signature_id = alert.get("signature_id", 0)
        category_raw = alert.get("category", "")
        severity = alert.get("severity", 3)
        action = alert.get("action", "allowed")

        # Parse timestamp - UniFi uses milliseconds (or seconds/ISO string)
        timestamp_value = event.get("timestamp")
        if timestamp_value is None:
            timestamp_value = event.get("time")
        if timestamp_value is not None:
            try:
                timestamp = normalize_timestamp(timestamp_value)
            except (ValueError, TypeError, OverflowError, OSError):
                timestamp = datetime.now(timezone.utc)
        else:
            timestamp = datetime.now(timezone.utc)

        # Parse signature to get friendly category
        _, friendly_name, _ = parse_signature_category(signature)

        # Determine if blocked
        blocked = is_action_blocked(action)

        return cls(
            id=event.get("_id", ""),
            timestamp=timestamp,
            src_ip=event.get("src_ip", ""),
            src_port=event.get("src_port"),
            dest_ip=event.get("dest_ip", ""),
            dest_port=event.get("dest_port"),
            proto=event.get("proto", ""),
            signature=signature,
            signature_id=signature_id,
            category_raw=category_raw,
            severity=severity,
            action=action,
            category_friendly=friendly_name,
            is_blocked=blocked,
        )

    @classmethod
    def from_mongodb_alert(cls, alert: dict[str, Any]) -> "IPSEvent":
        """Factory for creating IPSEvent from MongoDB THREAT_BLOCKED_V3 alert.

        MongoDB alerts from UniFi devices contain limited information compared
        to the full IPS event data. Signature details are NOT stored in MongoDB
        and are enriched by the UI from encrypted rule databases.

        Args:
            alert: Normalized alert dictionary from MongoIPSCollector

        Returns:
            IPSEvent instance with available fields populated
        """
        # Timestamp may already be datetime or need conversion
        timestamp_value = alert.get("timestamp")
        if isinstance(timestamp_value, datetime):
            timestamp = timestamp_value
        elif isinstance(timestamp_value, (int, float)):
            # Assume milliseconds if large
            if timestamp_value > 1000000000000:
                timestamp = datetime.fromtimestamp(timestamp_value / 1000, tz=timezone.utc)
            else:
                timestamp = datetime.fromtimestamp(timestamp_value, tz=timezone.utc)
        else:
            timestamp = datetime.now(timezone.utc)

        # Build a descriptive signature from available info
        src_ip = alert.get("src_ip", "unknown")
        dest_ip = alert.get("dest_ip", "")
        severity_str = alert.get("severity_str", "MEDIUM")

        # Use source IP as the signature to group by attacker
        # This makes each source IP a separate threat summary
        signature = f"Blocked Threat from {src_ip}"

        # Create a more informative category name showing the threat direction
        if dest_ip:
            category_friendly = f"Blocked: {src_ip} → {dest_ip}"
        else:
            category_friendly = f"Blocked: {src_ip}"

        return cls(
            id=alert.get("_id", ""),
            timestamp=timestamp,
            src_ip=src_ip,
            src_port=alert.get("src_port"),
            dest_ip=dest_ip,
            dest_port=alert.get("dest_port"),
            proto=alert.get("proto", ""),
            signature=signature,
            signature_id=alert.get("signature_id", 0),
            category_raw=alert.get("category_raw", "blocked"),
            severity=alert.get("severity", 2),
            action=alert.get("action", "blocked"),
            category_friendly=category_friendly,
            is_blocked=True,  # MongoDB alerts are always blocked threats
        )

    @classmethod
    def from_postgres_alert(cls, alert: dict[str, Any]) -> "IPSEvent":
        """Factory for creating IPSEvent from UniFi 11+ PostgreSQL THREAT% alert."""
        timestamp_value = alert.get("timestamp")
        if timestamp_value is not None:
            try:
                timestamp = normalize_timestamp(timestamp_value)
            except (ValueError, TypeError, OverflowError, OSError):
                timestamp = datetime.now(timezone.utc)
        else:
            timestamp = datetime.now(timezone.utc)

        src_ip = alert.get("src_ip") or "unknown"
        dest_ip = alert.get("dest_ip") or ""
        action = str(alert.get("action") or "blocked")
        blocked = is_action_blocked(action)
        raw_sig = str(alert.get("signature") or "")
        is_generic = not raw_sig or raw_sig.startswith(("Blocked Threat (", "Detected Threat ("))

        if not is_generic:
            signature = raw_sig
            _, category_friendly, _ = parse_signature_category(signature)
        else:
            verb = "Blocked" if blocked else "Detected"
            signature = f"{verb} Threat from {src_ip}"
            category_friendly = f"{verb}: {src_ip} → {dest_ip}" if dest_ip else f"{verb}: {src_ip}"

        return cls(
            id=str(alert.get("_id") or ""),
            timestamp=timestamp,
            src_ip=src_ip,
            src_port=alert.get("src_port"),
            dest_ip=dest_ip,
            dest_port=alert.get("dest_port"),
            proto=str(alert.get("proto") or ""),
            signature=signature,
            signature_id=int(alert.get("signature_id") or 0),
            category_raw=str(alert.get("category_raw") or action),
            severity=int(alert.get("severity") or 2),
            action=action,
            category_friendly=category_friendly,
            is_blocked=blocked,
        )
