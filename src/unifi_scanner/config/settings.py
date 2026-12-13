"""Pydantic settings models for UniFi Scanner configuration."""

from __future__ import annotations

import os
from typing import Any, Dict, List, Literal, Optional, Tuple, Type

import yaml
from pydantic import Field, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)


class YamlConfigSettingsSource(PydanticBaseSettingsSource):
    """Custom settings source that loads values from a YAML file.

    The YAML file path is determined by the CONFIG_PATH environment variable.
    """

    def get_field_value(
        self, field: Any, field_name: str
    ) -> Tuple[Any, str, bool]:
        """Get field value from YAML config."""
        yaml_config = self._load_yaml_config()
        field_value = yaml_config.get(field_name)
        return field_value, field_name, False

    def _load_yaml_config(self) -> Dict[str, Any]:
        """Load YAML configuration file."""
        config_path = os.environ.get("CONFIG_PATH")
        if not config_path:
            return {}

        try:
            with open(config_path) as f:
                data = yaml.safe_load(f)
                return data if isinstance(data, dict) else {}
        except (FileNotFoundError, yaml.YAMLError, PermissionError):
            # Errors will be handled by loader.py
            return {}

    def __call__(self) -> Dict[str, Any]:
        """Return the YAML config values."""
        return self._load_yaml_config()


class UnifiSettings(BaseSettings):
    """UniFi Scanner configuration settings.

    Configuration is loaded in the following precedence (highest to lowest):
    1. Environment variables (UNIFI_ prefix)
    2. Docker secrets (_FILE pattern, applied via env)
    3. YAML configuration file (via CONFIG_PATH)
    4. Default values
    """

    model_config = SettingsConfigDict(
        env_prefix="UNIFI_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Required settings (or API key for v11.x Integration API)
    host: str = Field(
        default="",
        description="UniFi Controller hostname or IP address",
    )
    username: str = Field(
        default="",
        description="UniFi admin username (must be local account, not cloud SSO)",
    )
    password: str = Field(
        default="",
        description="UniFi admin password",
    )

    # UniFi Network Integration API v11.x+ settings (X-API-Key)
    api_key: Optional[str] = Field(
        default=None,
        description="UniFi Network Integration API key (X-API-Key) for v11.x+ local or Cloud Connector access",
    )
    console_id: Optional[str] = Field(
        default=None,
        description="UniFi Cloud Connector console ID (when set with api_key, connects via api.ui.com)",
    )
    api_mode: Literal["auto", "legacy", "integration"] = Field(
        default="auto",
        description="API mode: auto (hybrid when api_key set), legacy (cookie/CSRF only), or integration (official v1 API only)",
    )

    # Optional connection settings
    port: Optional[int] = Field(
        default=None,
        description="Controller port (auto-detected from 443, 8443, 11443 if not set)",
        ge=1,
        le=65535,
    )
    verify_ssl: bool = Field(
        default=True,
        description="Verify SSL certificates (set to false for self-signed certs)",
    )
    site: Optional[str] = Field(
        default=None,
        description="UniFi site name (auto-discovered if not set)",
    )

    # Timeout and retry settings
    connect_timeout: int = Field(
        default=10,
        description="Connection timeout in seconds",
        gt=0,
    )
    max_retries: int = Field(
        default=5,
        description="Maximum number of retry attempts on connection failure",
        ge=0,
    )
    poll_interval: int = Field(
        default=300,
        description="Polling interval in seconds",
        gt=0,
    )

    # Logging settings
    log_level: str = Field(
        default="INFO",
        description="Logging level: DEBUG, INFO, WARNING, ERROR",
    )
    log_format: Literal["json", "text"] = Field(
        default="json",
        description="Log output format: json (production) or text (development)",
    )

    # SSH fallback settings
    ssh_username: Optional[str] = Field(
        default=None,
        description="SSH username for fallback (defaults to username if not set)",
    )
    ssh_password: Optional[str] = Field(
        default=None,
        description="SSH password for fallback (defaults to password if not set)",
    )
    ssh_timeout: float = Field(
        default=30.0,
        ge=5.0,
        le=300.0,
        description="SSH command timeout in seconds",
    )
    ssh_enabled: bool = Field(
        default=True,
        description="Enable SSH fallback when API is insufficient",
    )
    ssh_key_path: Optional[str] = Field(
        default=None,
        description="Path to SSH private key file for key-based authentication",
    )
    ssh_key_passphrase: Optional[str] = Field(
        default=None,
        description="Passphrase for SSH private key (if encrypted)",
    )
    ssh_host_key_fingerprint: Optional[str] = Field(
        default=None,
        description="Expected SSH host key fingerprint (SHA256:... or MD5 hex) for strict verification",
    )

    # Email delivery settings
    email_enabled: bool = Field(
        default=False,
        description="Enable email delivery of reports",
    )
    smtp_host: Optional[str] = Field(
        default=None,
        description="SMTP server hostname",
    )
    smtp_port: int = Field(
        default=587,
        description="SMTP server port (587 for STARTTLS, 465 for implicit TLS)",
        ge=1,
        le=65535,
    )
    smtp_user: Optional[str] = Field(
        default=None,
        description="SMTP authentication username",
    )
    smtp_password: Optional[str] = Field(
        default=None,
        description="SMTP authentication password",
    )
    smtp_use_tls: bool = Field(
        default=True,
        description="Use TLS for SMTP connection",
    )
    email_from: str = Field(
        default="unifi-scanner@localhost",
        description="From address for sent emails",
    )
    email_recipients: str = Field(
        default="",
        description="Comma-separated list of recipient email addresses (all via BCC)",
    )
    timezone: str = Field(
        default="UTC",
        description="Timezone for report timestamps and email subjects",
    )

    # File output settings
    file_enabled: bool = Field(
        default=False,
        description="Enable file output of reports",
    )
    file_output_dir: Optional[str] = Field(
        default=None,
        description="Directory path for report file output",
    )
    file_format: Literal["html", "text", "both"] = Field(
        default="both",
        description="Report format(s) to save: html, text, or both",
    )
    file_retention_days: int = Field(
        default=30,
        description="Number of days to retain report files (0 = keep forever)",
        ge=0,
    )

    # Schedule settings
    schedule_preset: Optional[str] = Field(
        default=None,
        description="Schedule preset: daily_8am, daily_6pm, weekly_monday_8am, weekly_friday_5pm",
    )
    schedule_cron: Optional[str] = Field(
        default=None,
        description="Custom cron expression (5-field format: min hour day month weekday)",
    )
    schedule_timezone: str = Field(
        default="UTC",
        description="Timezone for schedule (IANA format, e.g., America/New_York)",
    )

    # State persistence settings
    initial_lookback_hours: int = Field(
        default=24,
        description="Hours of history to process on first run (when no state file exists)",
        gt=0,
        le=720,  # Max 30 days to match API limits
    )

    # WebSocket settings (for UniFi Network 10.x+ real-time events)
    websocket_enabled: bool = Field(
        default=True,
        description="Enable WebSocket for real-time WiFi events (required for UniFi 10.x+)",
    )
    websocket_buffer_size: int = Field(
        default=10000,
        description="Maximum WebSocket events to buffer between reports",
        ge=100,
        le=100000,
    )

    # Cloudflare integration settings (optional)
    cloudflare_api_token: Optional[str] = Field(
        default=None,
        description="Cloudflare API token for WAF, DNS, and tunnel data",
    )
    cloudflare_account_id: Optional[str] = Field(
        default=None,
        description="Cloudflare account ID (required for tunnel status, auto-discovered from zones if not set)",
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: Type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> Tuple[PydanticBaseSettingsSource, ...]:
        """Customize settings sources to set precedence.

        Order (first = highest priority):
        1. init_settings (constructor arguments - rarely used)
        2. env_settings (environment variables with UNIFI_ prefix)
        3. dotenv_settings (.env file)
        4. yaml_settings (CONFIG_PATH YAML file)
        5. file_secret_settings (not used, handled by loader)
        """
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            YamlConfigSettingsSource(settings_cls),
        )

    @field_validator("port", mode="before")
    @classmethod
    def parse_optional_port(cls, v: Any) -> Any:
        """Convert empty strings to None for optional port field."""
        if v == "" or v is None:
            return None
        return v

    @field_validator("smtp_port", mode="before")
    @classmethod
    def parse_smtp_port(cls, v: Any) -> Any:
        """Use default for empty smtp_port."""
        if v == "" or v is None:
            return 587  # Return default
        return v

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        """Validate and normalize log level."""
        valid_levels = {"DEBUG", "INFO", "WARNING", "WARN", "ERROR", "CRITICAL"}
        normalized = v.upper()
        if normalized == "WARN":
            normalized = "WARNING"
        if normalized not in valid_levels:
            raise ValueError(
                f"Invalid log level '{v}'. Must be one of: DEBUG, INFO, WARNING, ERROR"
            )
        return normalized

    @field_validator("host")
    @classmethod
    def validate_host(cls, v: str) -> str:
        """Normalize host whitespace."""
        return v.strip() if v else ""

    @field_validator("username")
    @classmethod
    def validate_username(cls, v: str) -> str:
        """Normalize username whitespace."""
        return v.strip() if v else ""

    @model_validator(mode="after")
    def validate_auth_config(self) -> "UnifiSettings":
        """Validate authentication and target host/console settings."""
        has_api_key = bool(self.api_key and self.api_key.strip())
        has_host = bool(self.host and self.host.strip())
        has_console = bool(self.console_id and self.console_id.strip())
        has_username = bool(self.username and self.username.strip())

        if self.api_mode == "integration":
            if not has_api_key:
                raise ValueError("api_key is required when api_mode is 'integration'")
            if not (has_host or has_console):
                raise ValueError("host or console_id is required when api_mode is 'integration'")
        elif self.api_mode == "legacy":
            if not has_host:
                raise ValueError("Host cannot be empty")
            if not has_username:
                raise ValueError("Username cannot be empty")
        else:  # auto
            if has_api_key:
                if not (has_host or has_console):
                    raise ValueError("host or console_id is required when api_key is set")
            else:
                if not has_host:
                    raise ValueError("Host cannot be empty")
                if not has_username:
                    raise ValueError("Username cannot be empty")

        return self

    @field_validator("schedule_preset")
    @classmethod
    def validate_schedule_preset(cls, v: Optional[str]) -> Optional[str]:
        """Validate schedule preset is a known preset."""
        if v is None:
            return None
        valid_presets = {
            "daily_8am",
            "daily_6pm",
            "weekly_monday_8am",
            "weekly_friday_5pm",
        }
        if v not in valid_presets:
            raise ValueError(
                f"Invalid schedule preset '{v}'. "
                f"Must be one of: {', '.join(sorted(valid_presets))}"
            )
        return v

    @model_validator(mode="after")
    def validate_email_config(self) -> "UnifiSettings":
        """Validate email configuration consistency.

        If email_enabled is True, smtp_host must be set.
        """
        if self.email_enabled and not self.smtp_host:
            raise ValueError(
                "smtp_host is required when email_enabled is True. "
                "Set UNIFI_SMTP_HOST, UNIFI_EMAIL_RECIPIENTS, and optionally "
                "UNIFI_SMTP_USER / UNIFI_SMTP_PASSWORD for authentication."
            )
        return self

    @model_validator(mode="after")
    def validate_file_config(self) -> "UnifiSettings":
        """Validate file output configuration consistency.

        If file_enabled is True, file_output_dir must be set.
        """
        if self.file_enabled and not self.file_output_dir:
            raise ValueError("file_output_dir is required when file_enabled is True")
        return self

    @property
    def effective_timezone(self) -> str:
        """Resolve effective display timezone (UNIFI_TIMEZONE overrides default UTC)."""
        if self.timezone and self.timezone != "UTC":
            return self.timezone
        return self.schedule_timezone

    def get_email_recipients(self) -> List[str]:
        """Parse email_recipients string into a list of addresses.

        Returns:
            List of email addresses, filtered for empty strings.
        """
        if not self.email_recipients:
            return []
        return [addr.strip() for addr in self.email_recipients.split(",") if addr.strip()]

    def __repr__(self) -> str:
        """Return safe representation with secret values redacted."""
        return (
            f"UnifiSettings(host={self.host!r}, username={self.username!r}, "
            f"api_mode={self.api_mode!r}, console_id={self.console_id!r}, "
            f"site={self.site!r}, has_api_key={bool(self.api_key)})"
        )
