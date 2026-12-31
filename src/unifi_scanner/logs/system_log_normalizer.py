"""Shared normalizer for UniFi Network 11+ system-log and threat rows.

Supports both internal v2 HTTP API (`/v2/api/site/{site}/system-log/all`)
and PostgreSQL (`logs.system_log`) payloads, which share the same `key` and
`parameters` schema (using `id` in v2 HTTP and `target_id` in PostgreSQL).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from unifi_scanner.models import LogEntry, LogSource
from unifi_scanner.utils.timestamps import normalize_timestamp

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

_RADIO_BAND_LABELS: dict[str, str] = {
    "ng": "2.4 GHz",
    "na": "5 GHz",
    "6e": "6 GHz",
}


def _as_dict(value: Any) -> dict[str, Any]:
    """Return dict if value is a dict, else empty dict."""
    return value if isinstance(value, dict) else {}


def _parse_params(raw_params: Any) -> dict[str, Any]:
    """Parse parameters from dict or JSON string."""
    if isinstance(raw_params, str):
        try:
            raw_params = json.loads(raw_params)
        except json.JSONDecodeError:
            return {}
    return _as_dict(raw_params)


def _extract_device_info(block: dict[str, Any]) -> tuple[str | None, str | None]:
    """Extract (device_name, device_mac) from a UniFi system_log parameter object."""
    name = block.get("name")
    mac = block.get("id") or block.get("target_id") or block.get("mac")
    return (str(name) if name else None, str(mac) if mac else None)


def _param_value(params: dict[str, Any], key: str) -> str | None:
    """Extract a scalar display value from a UniFi system_log parameter object."""
    block = _as_dict(params.get(key))
    val = block.get("name") or block.get("id") or block.get("target_id")
    return str(val) if val not in (None, "") else None


def _format_radio_band(code: str | None) -> str | None:
    """Convert UniFi radio_band code (ng/na/6e) to a human-readable band."""
    if not code:
        return None
    return _RADIO_BAND_LABELS.get(code.lower(), code)


def _parse_timestamp_safe(raw_ts: Any) -> datetime:
    """Normalize UniFi epoch/ISO timestamp, falling back to UTC now."""
    if raw_ts is not None:
        try:
            return normalize_timestamp(raw_ts)
        except (ValueError, TypeError, OverflowError, OSError):
            pass
    return datetime.now(timezone.utc)


def normalize_system_log_entry(
    row: dict[str, Any],
    source: LogSource = LogSource.API,
) -> LogEntry:
    """Normalize a UniFi 11+ system-log row (v2 HTTP or PostgreSQL) into LogEntry."""
    key = str(row.get("key") or "UNKNOWN")
    params = _parse_params(row.get("parameters"))
    timestamp = _parse_timestamp_safe(row.get("timestamp"))

    device = _as_dict(params.get("DEVICE"))
    console = _as_dict(params.get("CONSOLE_NAME"))
    connected_device = _as_dict(params.get("CONNECTED_DEVICE"))
    device_with_port = _as_dict(params.get("DEVICE_WITH_PORT"))
    uplink = _as_dict(params.get("UPLINK"))
    duration = _as_dict(params.get("DURATION"))
    power_device = _as_dict(params.get("DEVICE_POWER"))
    port_info = _as_dict(params.get("PORT")) or _as_dict(params.get("OUTLET"))

    device_name, device_mac = _extract_device_info(device)
    console_name, _ = _extract_device_info(console)

    extra_raw: dict[str, Any] = {}

    if key == "AP_CHANGED_CHANNELS":
        ch_from = _param_value(params, "PREVIOUS_CHANNEL") or "Unknown"
        ch_to = _param_value(params, "CHANNEL") or "Unknown"
        ch_block = _as_dict(params.get("CHANNEL"))
        prev_block = _as_dict(params.get("PREVIOUS_CHANNEL"))
        radio_band = ch_block.get("radio_band") or prev_block.get("radio_band")
        band_display = _format_radio_band(str(radio_band) if radio_band else None)
        extra_raw["channel_from"] = ch_from
        extra_raw["channel_to"] = ch_to
        if radio_band:
            extra_raw["radio_band"] = str(radio_band)
        if band_display:
            extra_raw["radio_band_display"] = band_display
        target_label = device_name or device_mac or "AP"
        band_prefix = f"{band_display} " if band_display else ""
        message = f"{target_label} changed {band_prefix}channel from {ch_from} to {ch_to}"

    elif key == "AP_DETECTED_RADAR_V2":
        ch = _param_value(params, "CHANNEL")
        freq = _param_value(params, "FREQUENCY")
        if ch:
            extra_raw["channel_to"] = ch
        if freq:
            extra_raw["radio_band_display"] = freq
        target_label = device_name or device_mac or "AP"
        details = ", ".join(p for p in (f"Channel {ch}" if ch else None, freq) if p)
        message = f"Radar detected on {target_label}" + (f" ({details})" if details else "")

    elif key == "NEGOTIATED_LOW_UPLINK_PORT_SPEED":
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
        devices_block = _as_dict(params.get("DEVICES"))
        downlinks = devices_block.get("devices")
        downlink_names = [
            str(d.get("name") or d.get("mac") or "device")
            for d in downlinks
            if isinstance(d, dict)
        ] if isinstance(downlinks, list) else []

        parts = [f"{target_label} became unreachable"]
        if uplink_name and uplink_port:
            parts.append(f"(uplink: {uplink_name} Port {uplink_port})")
        elif uplink_name:
            parts.append(f"(uplink: {uplink_name})")
        if downlink_names:
            preview = ", ".join(downlink_names[:5])
            suffix = f" +{len(downlink_names) - 5} more" if len(downlink_names) > 5 else ""
            parts.append(f"affecting {len(downlink_names)} downlink(s): {preview}{suffix}")
        message = " ".join(parts)

    elif key == "DEVICE_RECONNECTED":
        target_label = device_name or device_mac or "Device"
        dur_name = duration.get("name")
        message = f"{target_label} reconnected after {dur_name}" if dur_name else f"{target_label} reconnected"

    elif key == "POWER_SUPERVISOR_POWER_CYCLE_TRIGGERED_DEVICE":
        target_label = device_name or device_mac or "Device"
        power_name = power_device.get("name")
        port_name = port_info.get("name")
        location = " ".join(str(x) for x in (power_name, port_name) if x)
        if location:
            message = f"Auto-recovery PoE power-cycled {target_label} on {location}"
        else:
            message = f"Auto-recovery PoE power-cycled {target_label}"

    elif key == "AP_CHANGED_CHANNELS":  # pragma: no cover - handled above
        target_label = device_name or device_mac or "AP"
        message = f"{target_label} changed wireless channel"

    elif key.startswith("NETWORK_WAN_"):
        device_name = device_name or console_name or "Gateway"
        wan_id = _param_value(params, "WAN_ID")
        isp_name = _param_value(params, "ISP_NAME")
        port_val = _param_value(params, "PORT")
        dur_val = _param_value(params, "DURATION")
        count_val = _param_value(params, "COUNT")
        wan_desc = " ".join(p for p in (wan_id, f"({isp_name})" if isp_name else None) if p)
        port_desc = f" on port {port_val}" if port_val else ""

        if "RESTORED" in key:
            dur_desc = f" after {dur_val}" if dur_val else ""
            message = f"WAN connection {wan_desc or ''} restored on {device_name}{port_desc}{dur_desc}".replace("  ", " ")
        else:
            extra_parts = []
            if count_val:
                extra_parts.append(f"{count_val} times")
            if dur_val:
                extra_parts.append(f"for {dur_val}")
            extra_str = f" ({', '.join(extra_parts)})" if extra_parts else ""
            message = f"WAN connection failure on {device_name} {wan_desc}{port_desc}{extra_str}".replace("  ", " ")

    elif key.startswith("ISP_"):
        device_name = device_name or console_name or "Gateway"
        wan_id = _param_value(params, "WAN_ID")
        isp_name = _param_value(params, "ISP_NAME")
        port_val = _param_value(params, "PORT")
        latency_val = _param_value(params, "LATENCY")
        wan_desc = " ".join(p for p in (wan_id, f"({isp_name})" if isp_name else None) if p)
        port_desc = f" on port {port_val}" if port_val else ""
        if "LATENCY" in key:
            lat_desc = f" ({latency_val} ms)" if latency_val else ""
            message = f"High ISP latency{lat_desc} on {device_name} {wan_desc}{port_desc}".replace("  ", " ")
        else:
            message = f"ISP packet loss detected on {device_name} {wan_desc}{port_desc}".replace("  ", " ")

    elif key == "FIRMWARE_UPDATED_V2":
        target_label = device_name or device_mac or "Device"
        prev_ver = _param_value(params, "PREVIOUS_VERSION")
        new_ver = _param_value(params, "VERSION")
        if prev_ver and new_ver:
            message = f"{target_label} firmware updated from {prev_ver} to {new_ver}"
        elif new_ver:
            message = f"{target_label} firmware updated to {new_ver}"
        else:
            message = f"{target_label} firmware updated"

    elif key == "NETWORK_UPDATED":
        app_name = _param_value(params, "APPLICATION") or "UniFi Network"
        device_name = console_name or app_name
        prev_ver = _param_value(params, "PREVIOUS_VERSION")
        new_ver = _param_value(params, "VERSION")
        if prev_ver and new_ver:
            message = f"{app_name} updated from {prev_ver} to {new_ver}"
        elif new_ver:
            message = f"{app_name} updated to {new_ver}"
        else:
            message = f"{app_name} updated"

    else:
        target_label = device_name or device_mac or "System"
        message = f"{key}: {target_label}"

    raw_data: dict[str, Any] = {
        "parameters": params,
        "severity": row.get("severity"),
        "id": row.get("id"),
        "category": row.get("category"),
        **extra_raw,
    }

    return LogEntry(
        timestamp=timestamp,
        source=source,
        device_mac=device_mac,
        device_name=device_name,
        event_type=key,
        message=message,
        raw_data=raw_data,
        metadata={
            "source_type": "v2_system_log" if source == LogSource.API else "postgresql",
            "system_log_id": row.get("id"),
            "unifi_severity": row.get("severity"),
        },
    )


def normalize_threat_alert(row: dict[str, Any]) -> dict[str, Any]:
    """Normalize a THREAT% row (v2 HTTP or PostgreSQL) into an IPS alert dict."""
    params = _parse_params(row.get("parameters"))

    src_ip_data = _as_dict(params.get("SRC_IP") or params.get("SRC_CLIENT"))
    src_ip = str(
        src_ip_data.get("ip")
        or src_ip_data.get("id")
        or src_ip_data.get("target_id")
        or src_ip_data.get("name")
        or ""
    )

    dst_ip_data = _as_dict(params.get("DST_IP") or params.get("DST_CLIENT"))
    dst_ip = str(
        dst_ip_data.get("ip")
        or dst_ip_data.get("id")
        or dst_ip_data.get("target_id")
        or dst_ip_data.get("name")
        or ""
    )

    device_data = _as_dict(params.get("DEVICE"))
    device_name = str(device_data.get("name") or "")
    device_model = str(device_data.get("model") or "")

    raw_ts = row.get("timestamp")
    if raw_ts is None:
        raw_ts = row.get("time")
    timestamp = _parse_timestamp_safe(raw_ts)

    key = str(row.get("key") or "")
    inner_alert = _as_dict(params.get("inner_alert"))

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
