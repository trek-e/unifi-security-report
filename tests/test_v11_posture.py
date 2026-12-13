"""Tests for UniFi Network v11 posture analyzer, v11 device health telemetry, and regression fixes."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from unifi_scanner.analysis.device_health import DeviceHealthAnalyzer, DeviceStats
from unifi_scanner.analysis.store import FindingStore
from unifi_scanner.analysis.v11_posture import V11PostureAnalyzer
from unifi_scanner.models.enums import Category, Severity
from unifi_scanner.models.finding import Finding
from unifi_scanner.models.report import Report


class TestV11PostureAnalyzer:
    """Tests for V11PostureAnalyzer checks."""

    def test_pending_devices_create_medium_security_finding(self):
        analyzer = V11PostureAnalyzer()
        findings = analyzer.analyze(
            pending_devices=[
                {
                    "macAddress": "aa:bb:cc:dd:ee:01",
                    "ipAddress": "192.168.1.99",
                    "model": "U6-Pro",
                    "state": "PENDING_ADOPTION",
                }
            ]
        )
        assert len(findings) == 1
        assert findings[0].severity == Severity.MEDIUM
        assert findings[0].category == Category.SECURITY
        assert "U6-Pro" in findings[0].title

    def test_firewall_audit_detects_permissive_external_and_disabled_report_flow(self):
        analyzer = V11PostureAnalyzer()
        zones = [
            {"id": "z-ext", "name": "External"},
            {"id": "z-int", "name": "Internal"},
        ]
        policies = [
            {
                "id": "p-allow",
                "name": "Open External",
                "enabled": True,
                "metadata": {"origin": "USER_DEFINED"},
                "action": {"type": "ALLOW"},
                "source": {"zoneId": "z-ext"},
                "destination": {"zoneId": "z-int"},
                "loggingEnabled": True,
                "reportFlowEnabled": True,
            },
            {
                "id": "p-block",
                "name": "Silent Block",
                "enabled": True,
                "metadata": {"origin": "USER_DEFINED"},
                "action": {"type": "BLOCK"},
                "source": {"zoneId": "z-ext"},
                "destination": {"zoneId": "z-int"},
                "loggingEnabled": True,
                "reportFlowEnabled": False,
            },
            {
                "id": "p-sys",
                "name": "System Default",
                "enabled": True,
                "metadata": {"origin": "SYSTEM_DEFINED"},
                "action": {"type": "BLOCK"},
                "source": {"zoneId": "z-ext"},
                "destination": {"zoneId": "z-int"},
                "loggingEnabled": False,
                "reportFlowEnabled": False,
            },
        ]
        findings = analyzer.analyze(firewall_zones=zones, firewall_policies=policies)
        assert len(findings) == 2
        severe = [f for f in findings if f.severity == Severity.SEVERE]
        low = [f for f in findings if f.severity == Severity.LOW]
        assert len(severe) == 1
        assert "Open External" in severe[0].title
        assert len(low) == 1
        assert "reportFlowEnabled=false" in low[0].description

    def test_firmware_updates_summary(self):
        analyzer = V11PostureAnalyzer()
        findings = analyzer.analyze(
            devices=[
                {"name": "Core-SW", "firmwareVersion": "7.0.50", "firmwareUpdatable": True},
                {"name": "AP-1", "firmwareVersion": "6.6.77", "firmwareUpdatable": False},
            ]
        )
        assert len(findings) == 1
        assert findings[0].severity == Severity.LOW
        assert findings[0].category == Category.SYSTEM
        assert "Core-SW" in findings[0].description


class TestV11DeviceHealth:
    """Tests for v11 DeviceStats mapping and DeviceHealthAnalyzer checks."""

    def test_from_integration_api_and_analyzer_findings(self):
        device = {
            "id": "dev-1",
            "macAddress": "aa:bb:cc:dd:ee:ff",
            "name": "Lobby-SW",
            "model": "USW-Pro-24-PoE",
            "state": "U5G_INCORRECT_TOPOLOGY",
            "supported": False,
            "firmwareVersion": "7.1.0",
            "firmwareUpdatable": True,
            "features": ["switching"],
        }
        details = {
            "interfaces": {
                "ports": [
                    {"idx": 5, "poe": {"enabled": True, "state": "LIMITED"}},
                    {"idx": 6, "poe": {"enabled": True, "state": "UP"}},
                ]
            }
        }
        stats = {
            "cpuUtilizationPct": 45.2,
            "memoryUtilizationPct": 62.0,
            "uptimeSec": 3600,
            "loadAverage1Min": 1.25,
            "interfaces": {"radios": [{"frequencyGHz": 5, "txRetriesPct": 35.5}]},
        }

        ds = DeviceStats.from_integration_api(device, details=details, stats=stats)
        assert ds.device_type == "usw"
        assert ds.poe_limited_ports == [5]
        assert ds.max_radio_tx_retries_pct == 35.5
        assert ds.supported is False

        result = DeviceHealthAnalyzer().analyze_devices([ds])
        categories = {f.category for f in result.critical_findings + result.warning_findings}
        assert {"state", "poe", "wireless", "lifecycle"}.issubset(categories)


class TestCodeReviewRegressions:
    """Regression tests for critical/high code review fixes."""

    def test_finding_store_preserves_separate_incidents_outside_window(self):
        store = FindingStore(cluster_window=timedelta(hours=1))
        t1 = datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc)
        t2 = datetime(2026, 1, 1, 14, 0, tzinfo=timezone.utc)

        f1 = Finding(
            severity=Severity.SEVERE,
            category=Category.CONNECTIVITY,
            title="AP Offline",
            description="Lost contact",
            first_seen=t1,
            last_seen=t1,
            device_mac="aa:bb:cc:dd:ee:01",
        )
        f2 = Finding(
            severity=Severity.SEVERE,
            category=Category.CONNECTIVITY,
            title="AP Offline",
            description="Lost contact",
            first_seen=t2,
            last_seen=t2,
            device_mac="aa:bb:cc:dd:ee:01",
        )

        store.add_or_merge("EVT_AP_Lost_Contact", f1, uuid4(), t1)
        store.add_or_merge("EVT_AP_Lost_Contact", f2, uuid4(), t2)

        all_findings = store.get_all_findings()
        assert len(all_findings) == 2
        assert store.stats["total_findings"] == 2

    def test_report_generated_at_is_timezone_aware_utc(self):
        now = datetime.now(timezone.utc)
        report = Report(
            period_start=now - timedelta(hours=1),
            period_end=now,
            site_name="default",
            controller_type="udm_pro",
        )
        assert report.generated_at.tzinfo is not None
