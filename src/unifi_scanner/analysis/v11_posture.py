"""Security and posture analyzer for UniFi Network v11 Integration API data."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from unifi_scanner.models.enums import Category, Severity
from unifi_scanner.models.finding import Finding


class V11PostureAnalyzer:
    """Analyzes UniFi Network v11 Integration API resources for security/operational posture."""

    def analyze(
        self,
        *,
        pending_devices: list[dict[str, Any]] | None = None,
        firewall_zones: list[dict[str, Any]] | None = None,
        firewall_policies: list[dict[str, Any]] | None = None,
        devices: list[dict[str, Any]] | None = None,
        now: datetime | None = None,
    ) -> list[Finding]:
        """Run all available v11 posture checks and return Findings."""
        ts = now or datetime.now(timezone.utc)
        findings: list[Finding] = []

        if pending_devices:
            findings.extend(self.analyze_pending_devices(pending_devices, now=ts))
        if firewall_policies:
            findings.extend(
                self.analyze_firewall_policies(
                    firewall_zones or [], firewall_policies, now=ts
                )
            )
        if devices:
            findings.extend(self.analyze_firmware_updates(devices, now=ts))

        return findings

    def analyze_pending_devices(
        self,
        pending_devices: list[dict[str, Any]],
        *,
        now: datetime | None = None,
    ) -> list[Finding]:
        """Flag devices pending adoption (potential unauthorized or unprovisioned hardware)."""
        ts = now or datetime.now(timezone.utc)
        findings: list[Finding] = []

        for dev in pending_devices:
            mac = str(dev.get("macAddress") or "unknown")
            ip = str(dev.get("ipAddress") or "unknown")
            model = str(dev.get("model") or "Unknown")
            state = str(dev.get("state") or "PENDING_ADOPTION")

            findings.append(
                Finding(
                    severity=Severity.MEDIUM,
                    category=Category.SECURITY,
                    title=f"[Security] Unadopted device pending adoption ({model})",
                    description=(
                        f"UniFi device {model} (MAC: {mac}, IP: {ip}, state: {state}) is waiting "
                        "to be adopted on the network. Unadopted devices may indicate newly "
                        "connected hardware or an unauthorized device plugged into a switch port."
                    ),
                    remediation=(
                        "1. Verify whether this device is authorized hardware you intend to adopt\n"
                        "2. Adopt the device in UniFi Network if authorized\n"
                        "3. If unrecognized, locate and disconnect the physical port immediately"
                    ),
                    first_seen=ts,
                    last_seen=ts,
                    device_mac=mac if mac != "unknown" else None,
                    device_name=model,
                    metadata={
                        "rule_name": "v11_pending_device",
                        "event_type": "v11_pending_device",
                        "ip_address": ip,
                        "state": state,
                    },
                )
            )

        return findings

    def analyze_firewall_policies(
        self,
        zones: list[dict[str, Any]],
        policies: list[dict[str, Any]],
        *,
        now: datetime | None = None,
    ) -> list[Finding]:
        """Audit zone-based firewall policies, including v11 reportFlowEnabled & loggingEnabled."""
        ts = now or datetime.now(timezone.utc)
        zone_names: dict[str, str] = {
            str(z["id"]): str(z.get("name") or z["id"])
            for z in zones
            if isinstance(z, dict) and z.get("id")
        }

        findings: list[Finding] = []
        blind_spot_policies: list[str] = []

        for policy in policies:
            if not isinstance(policy, dict) or not policy.get("enabled", True):
                continue

            metadata = policy.get("metadata") or {}
            origin = str(metadata.get("origin") or "")
            if origin == "SYSTEM_DEFINED":
                continue

            name = str(policy.get("name") or policy.get("id") or "Unnamed Policy")
            action_obj = policy.get("action") or {}
            action_type = str(
                action_obj.get("type") if isinstance(action_obj, dict) else action_obj
            ).upper()

            source = policy.get("source") or {}
            dest = policy.get("destination") or {}
            src_zone_id = str(source.get("zoneId") or "")
            src_zone_name = zone_names.get(src_zone_id, src_zone_id)

            # Check overly permissive custom ALLOW from External zone
            if (
                action_type == "ALLOW"
                and "external" in src_zone_name.lower()
                and not source.get("trafficFilter")
                and not dest.get("trafficFilter")
            ):
                dst_zone_name = zone_names.get(str(dest.get("zoneId") or ""), "internal")
                findings.append(
                    Finding(
                        severity=Severity.SEVERE,
                        category=Category.SECURITY,
                        title=f"[Security] Permissive External firewall rule: {name}",
                        description=(
                            f"Custom firewall policy '{name}' allows traffic from zone "
                            f"'{src_zone_name}' to '{dst_zone_name}' without source or "
                            "destination traffic filters, exposing internal resources."
                        ),
                        remediation=(
                            "1. Restrict source/destination IPs and ports using Traffic Matching Lists\n"
                            "2. Enable loggingEnabled and reportFlowEnabled on the policy\n"
                            "3. Disable or delete the policy if unrestricted external access is unintended"
                        ),
                        first_seen=ts,
                        last_seen=ts,
                        metadata={
                            "rule_name": "v11_permissive_external_policy",
                            "event_type": "v11_firewall_audit",
                            "policy_id": policy.get("id"),
                        },
                    )
                )

            # Check v11 Insights Flows (reportFlowEnabled) and syslog (loggingEnabled) on BLOCK/REJECT
            if action_type in ("BLOCK", "REJECT"):
                missing = []
                if policy.get("reportFlowEnabled") is False:
                    missing.append("reportFlowEnabled=false")
                if policy.get("loggingEnabled") is False:
                    missing.append("loggingEnabled=false")
                if missing:
                    blind_spot_policies.append(f"{name} ({', '.join(missing)})")

        if blind_spot_policies:
            preview = "; ".join(blind_spot_policies[:5])
            extra = (
                f" (+{len(blind_spot_policies) - 5} more)"
                if len(blind_spot_policies) > 5
                else ""
            )
            findings.append(
                Finding(
                    severity=Severity.LOW,
                    category=Category.SECURITY,
                    title=(
                        f"[Security] {len(blind_spot_policies)} custom block "
                        "policy/policies have Insights Flows or logging disabled"
                    ),
                    description=(
                        "Custom BLOCK/REJECT firewall policies have v11 Insights Flows reporting "
                        "(reportFlowEnabled) or syslog logging (loggingEnabled) disabled, which "
                        f"can hide blocked traffic telemetry: {preview}{extra}."
                    ),
                    first_seen=ts,
                    last_seen=ts,
                    occurrence_count=len(blind_spot_policies),
                    metadata={
                        "rule_name": "v11_firewall_telemetry_disabled",
                        "event_type": "v11_firewall_audit",
                        "policies": blind_spot_policies,
                    },
                )
            )

        return findings

    def analyze_firmware_updates(
        self,
        devices: list[dict[str, Any]],
        *,
        now: datetime | None = None,
    ) -> list[Finding]:
        """Summarize adopted devices with available firmware updates."""
        ts = now or datetime.now(timezone.utc)
        updatable = [
            d for d in devices if isinstance(d, dict) and d.get("firmwareUpdatable") is True
        ]
        if not updatable:
            return []

        details = ", ".join(
            f"{d.get('name') or d.get('macAddress') or 'Unknown'} "
            f"({d.get('firmwareVersion') or 'unknown'})"
            for d in updatable[:10]
        )
        if len(updatable) > 10:
            details += f", +{len(updatable) - 10} more"

        return [
            Finding(
                severity=Severity.LOW,
                category=Category.SYSTEM,
                title=f"[System] Firmware updates available for {len(updatable)} device(s)",
                description=(
                    f"UniFi Network reports available firmware updates for: {details}."
                ),
                first_seen=ts,
                last_seen=ts,
                occurrence_count=len(updatable),
                metadata={
                    "rule_name": "v11_firmware_updates",
                    "event_type": "v11_firmware_updates",
                    "device_count": len(updatable),
                },
            )
        ]
