"""Device health models for normalized UniFi device statistics and health findings.

Provides pydantic models for processing device stats from the UniFi API,
and dataclasses for health analysis findings and results.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from unifi_scanner.models.enums import Severity


LEGACY_DEVICE_STATE_MAP: Dict[int, str] = {
    0: "OFFLINE",
    1: "ONLINE",
    2: "PENDING",
    4: "UPDATING",
    5: "PROVISIONING",
    6: "HEARTBEAT_MISSED",
    7: "ADOPTING",
    9: "ADOPTION_FAILED",
    10: "ADOPTION_FAILED",
    11: "ISOLATED",
}


def _parse_positive_int(value: Any) -> Optional[int]:
    """Parse a positive integer from API payload, returning None otherwise."""
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (ValueError, TypeError):
        return None
    return parsed if parsed > 0 else None


class DeviceStats(BaseModel):
    """Normalized device statistics from UniFi stat/device API.

    Captures all relevant fields from UniFi device statistics with
    parsed temperature and computed uptime display.
    """

    model_config = ConfigDict(from_attributes=True)

    # Device identification
    mac: str = Field(default="", description="Device MAC address")
    name: str = Field(default="Unknown", description="Device name")
    model: str = Field(default="Unknown", description="Device model")
    device_type: str = Field(
        default="unknown", description="Device type: uap, usw, ugw, udm"
    )

    # System stats (from system-stats object)
    cpu_percent: Optional[float] = Field(
        default=None, description="CPU usage percentage"
    )
    memory_percent: Optional[float] = Field(
        default=None, description="Memory usage percentage"
    )
    uptime_seconds: Optional[int] = Field(default=None, description="Uptime in seconds")

    # Temperature (from temps object or general_temperature)
    temperature_c: Optional[float] = Field(
        default=None, description="Device temperature in Celsius"
    )
    has_temperature: bool = Field(
        default=False, description="Whether device reports temperature"
    )

    # UniFi Network v11 Integration API telemetry (optional)
    state: Optional[str] = Field(
        default=None, description="Device state from v11 API (e.g., ONLINE, OFFLINE)"
    )
    firmware_version: Optional[str] = Field(
        default=None, description="Device firmware version"
    )
    firmware_updatable: bool = Field(
        default=False, description="Whether a firmware update is available"
    )
    supported: Optional[bool] = Field(
        default=None, description="Whether the hardware model is supported"
    )
    load_avg_1m: Optional[float] = Field(default=None, description="1-min load average")
    load_avg_5m: Optional[float] = Field(default=None, description="5-min load average")
    load_avg_15m: Optional[float] = Field(default=None, description="15-min load average")
    max_radio_tx_retries_pct: Optional[float] = Field(
        default=None, description="Highest wireless radio TX retries percentage"
    )
    poe_limited_ports: List[int] = Field(
        default_factory=list, description="Switch port indices with PoE LIMITED state"
    )
    uplink_type: Optional[str] = Field(
        default=None, description="Uplink type (e.g., wire, wireless)"
    )
    uplink_speed: Optional[int] = Field(
        default=None, description="Current uplink negotiated speed in Mbps"
    )
    uplink_max_speed: Optional[int] = Field(
        default=None, description="Maximum supported uplink speed in Mbps"
    )
    uplink_device_name: Optional[str] = Field(
        default=None, description="Upstream device name"
    )
    uplink_remote_port: Optional[int] = Field(
        default=None, description="Upstream switch port index"
    )

    @property
    def uptime_days(self) -> float:
        """Calculate uptime in days."""
        if self.uptime_seconds is None:
            return 0.0
        return self.uptime_seconds / 86400.0

    @property
    def uptime_display(self) -> str:
        """Format uptime as human-readable string (e.g., '2d 5h 30m')."""
        if self.uptime_seconds is None or self.uptime_seconds == 0:
            return "0m"

        seconds = self.uptime_seconds
        days = seconds // 86400
        seconds %= 86400
        hours = seconds // 3600
        seconds %= 3600
        minutes = seconds // 60

        parts = []
        if days > 0:
            parts.append(f"{days}d")
        if hours > 0 or days > 0:
            parts.append(f"{hours}h")
        parts.append(f"{minutes}m")

        return " ".join(parts)

    @classmethod
    def from_api_response(cls, response: Dict[str, Any]) -> "DeviceStats":
        """Factory for creating DeviceStats from raw UniFi stat/device API response.

        Args:
            response: Raw device dictionary from UniFi stat/device API

        Returns:
            DeviceStats instance with parsed fields
        """
        # Extract system stats if present
        system_stats = response.get("system-stats")
        cpu_percent: Optional[float] = None
        memory_percent: Optional[float] = None

        if isinstance(system_stats, dict):
            cpu_str = system_stats.get("cpu")
            if cpu_str is not None:
                try:
                    cpu_percent = float(cpu_str)
                except (ValueError, TypeError):
                    pass

            mem_str = system_stats.get("mem")
            if mem_str is not None:
                try:
                    memory_percent = float(mem_str)
                except (ValueError, TypeError):
                    pass

        # Parse temperature from temps dict or general_temperature
        temperature_c: Optional[float] = None
        has_temperature = False

        if response.get("has_temperature") is not False:
            # Try general_temperature first (simple float)
            general_temp = response.get("general_temperature")
            if general_temp is not None:
                try:
                    temperature_c = float(general_temp)
                    has_temperature = True
                except (ValueError, TypeError):
                    pass

            # Try temps dict if general_temperature not found
            if temperature_c is None:
                temps = response.get("temps")
                if isinstance(temps, dict) and temps:
                    # Prefer "Board (CPU)" if available, otherwise take first available
                    temp_str = temps.get("Board (CPU)")
                    if temp_str is None:
                        # Get first available temperature
                        temp_str = next(iter(temps.values()), None)

                    if temp_str is not None:
                        # Parse format like "72 C" or "158 F"
                        temperature_c = _parse_temperature_string(temp_str)
                        if temperature_c is not None:
                            has_temperature = True

        raw_state = response.get("state")
        state: Optional[str] = None
        if isinstance(raw_state, int) and not isinstance(raw_state, bool):
            state = LEGACY_DEVICE_STATE_MAP.get(raw_state)
        elif isinstance(raw_state, str) and raw_state.strip():
            state = raw_state.strip().upper()

        uplink = response.get("uplink")
        uplink_type: Optional[str] = None
        uplink_speed: Optional[int] = None
        uplink_max_speed: Optional[int] = None
        uplink_device_name: Optional[str] = None
        uplink_remote_port: Optional[int] = None
        if isinstance(uplink, dict):
            raw_uplink_type = uplink.get("type")
            if raw_uplink_type:
                uplink_type = str(raw_uplink_type).lower()
            uplink_speed = _parse_positive_int(uplink.get("speed"))
            uplink_max_speed = _parse_positive_int(uplink.get("max_speed"))
            raw_uplink_dev = uplink.get("uplink_device_name")
            if raw_uplink_dev:
                uplink_device_name = str(raw_uplink_dev)
            uplink_remote_port = _parse_positive_int(uplink.get("uplink_remote_port"))

        return cls(
            mac=response.get("mac") or "",
            name=response.get("name") or "Unknown",
            model=response.get("model") or "Unknown",
            device_type=response.get("type") or "unknown",
            cpu_percent=cpu_percent,
            memory_percent=memory_percent,
            uptime_seconds=response.get("uptime"),
            temperature_c=temperature_c,
            has_temperature=has_temperature,
            state=state,
            uplink_type=uplink_type,
            uplink_speed=uplink_speed,
            uplink_max_speed=uplink_max_speed,
            uplink_device_name=uplink_device_name,
            uplink_remote_port=uplink_remote_port,
        )

    @classmethod
    def from_integration_api(
        cls,
        device: Dict[str, Any],
        details: Optional[Dict[str, Any]] = None,
        stats: Optional[Dict[str, Any]] = None,
    ) -> "DeviceStats":
        """Create DeviceStats from official UniFi Network v11 Integration API payloads."""
        features = device.get("features") or []
        if isinstance(features, dict):
            feature_keys = set(features.keys())
        elif isinstance(features, list):
            feature_keys = set(features)
        else:
            feature_keys = set()

        if "gateway" in feature_keys:
            dev_type = "udm"
        elif "switching" in feature_keys:
            dev_type = "usw"
        elif "accessPoint" in feature_keys:
            dev_type = "uap"
        else:
            dev_type = "unknown"

        instance = cls(
            mac=device.get("macAddress") or "",
            name=device.get("name") or "Unknown",
            model=device.get("model") or "Unknown",
            device_type=dev_type,
        )
        instance.merge_integration_data(device, details=details, stats=stats)
        return instance

    def merge_integration_data(
        self,
        device: Dict[str, Any],
        details: Optional[Dict[str, Any]] = None,
        stats: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Merge UniFi Network v11 Integration API telemetry onto DeviceStats."""
        if device.get("state"):
            self.state = str(device["state"])
        if device.get("firmwareVersion"):
            self.firmware_version = str(device["firmwareVersion"])
        if "firmwareUpdatable" in device:
            self.firmware_updatable = bool(device["firmwareUpdatable"])
        if "supported" in device and device["supported"] is not None:
            self.supported = bool(device["supported"])

        if isinstance(details, dict):
            interfaces = details.get("interfaces") or {}
            ports = interfaces.get("ports") if isinstance(interfaces, dict) else None
            if isinstance(ports, list):
                limited: List[int] = []
                for port in ports:
                    if not isinstance(port, dict):
                        continue
                    poe = port.get("poe")
                    if isinstance(poe, dict) and poe.get("state") == "LIMITED":
                        idx = port.get("idx")
                        if isinstance(idx, int):
                            limited.append(idx)
                self.poe_limited_ports = sorted(limited)

        if isinstance(stats, dict):
            if self.cpu_percent is None and stats.get("cpuUtilizationPct") is not None:
                try:
                    self.cpu_percent = float(stats["cpuUtilizationPct"])
                except (ValueError, TypeError):
                    pass
            if self.memory_percent is None and stats.get("memoryUtilizationPct") is not None:
                try:
                    self.memory_percent = float(stats["memoryUtilizationPct"])
                except (ValueError, TypeError):
                    pass
            if self.uptime_seconds is None and stats.get("uptimeSec") is not None:
                try:
                    self.uptime_seconds = int(stats["uptimeSec"])
                except (ValueError, TypeError):
                    pass

            for src_key, dst_attr in (
                ("loadAverage1Min", "load_avg_1m"),
                ("loadAverage5Min", "load_avg_5m"),
                ("loadAverage15Min", "load_avg_15m"),
            ):
                if stats.get(src_key) is not None:
                    try:
                        setattr(self, dst_attr, float(stats[src_key]))
                    except (ValueError, TypeError):
                        pass

            interfaces = stats.get("interfaces") or {}
            radios = interfaces.get("radios") if isinstance(interfaces, dict) else None
            if isinstance(radios, list):
                retries: List[float] = []
                for radio in radios:
                    if isinstance(radio, dict) and radio.get("txRetriesPct") is not None:
                        try:
                            retries.append(float(radio["txRetriesPct"]))
                        except (ValueError, TypeError):
                            pass
                if retries:
                    self.max_radio_tx_retries_pct = max(retries)


def _parse_temperature_string(temp_str: str) -> Optional[float]:
    """Parse temperature string like '72 C', '72°C', or '158 F' to float Celsius.

    Args:
        temp_str: Temperature string in format like '72 C', '72.5°C', or '158 F'

    Returns:
        Temperature as float Celsius, or None if parsing fails
    """
    if not isinstance(temp_str, str):
        return None

    upper = temp_str.upper()
    is_fahrenheit = "F" in upper
    cleaned = upper.replace("°", "").replace("C", "").replace("F", "").strip()
    try:
        val = float(cleaned)
        if is_fahrenheit:
            return (val - 32.0) * 5.0 / 9.0
        return val
    except (ValueError, TypeError):
        return None


@dataclass
class DeviceHealthFinding:
    """Individual health finding for a device.

    Captures a specific health issue with threshold context and optional
    remediation guidance.
    """

    device_mac: str
    device_name: str
    severity: Severity
    category: str  # temp, poe, uptime, cpu, memory
    title: str
    description: str
    current_value: float
    threshold_value: float
    remediation: Optional[str] = None

    @property
    def is_critical(self) -> bool:
        """Check if this finding is critical (SEVERE severity)."""
        return self.severity == Severity.SEVERE


@dataclass
class DeviceHealthSummary:
    """Per-device health status summary."""

    device_mac: str
    device_name: str
    device_type: str
    critical_count: int
    warning_count: int
    is_healthy: bool


@dataclass
class DeviceHealthResult:
    """Aggregated device health analysis result.

    Contains all health findings grouped by severity, plus per-device
    summaries and overall counts.
    """

    critical_findings: List[DeviceHealthFinding] = field(default_factory=list)
    warning_findings: List[DeviceHealthFinding] = field(default_factory=list)
    device_summaries: List[DeviceHealthSummary] = field(default_factory=list)
    total_devices: int = 0
    healthy_devices: int = 0
    devices_with_warnings: int = 0
    devices_with_critical: int = 0

    @property
    def has_issues(self) -> bool:
        """Check if there are any health issues."""
        return len(self.critical_findings) > 0 or len(self.warning_findings) > 0
