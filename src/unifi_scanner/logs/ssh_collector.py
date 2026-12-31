"""SSH-based log collector for UniFi devices.

Provides fallback log collection when API access is insufficient.
Connects to UniFi devices via SSH and reads log files directly.
"""

import base64
import hashlib
import shlex
import socket
from typing import List, Optional

import paramiko
from paramiko import MissingHostKeyPolicy, PKey
import structlog

from unifi_scanner.models import DeviceType, LogEntry
from unifi_scanner.utils.crypto import (
    PQC_SSH_DISABLED_ALGORITHMS,
    format_sha256_fingerprint,
)

from .parser import LogParser

logger = structlog.get_logger(__name__)


class WarningHostKeyPolicy(MissingHostKeyPolicy):
    """Host key policy that logs a warning but allows connections.

    For home network tools connecting to known UniFi devices, strict host
    key validation can be cumbersome. This policy logs a warning on first
    connection but allows it to proceed, which is appropriate for internal
    network monitoring tools.

    For stricter validation, use host_key_fingerprint parameter.
    """

    def missing_host_key(
        self,
        client: paramiko.SSHClient,
        hostname: str,
        key: PKey,
    ) -> None:
        """Log warning when host key is not in known_hosts."""
        key_type = key.get_name()
        fingerprint = format_sha256_fingerprint(key)
        logger.warning(
            "ssh_host_key_not_verified",
            hostname=hostname,
            key_type=key_type,
            fingerprint=fingerprint,
            hint="Set UNIFI_SSH_HOST_KEY_FINGERPRINT for strict validation",
        )


class _FingerprintVerifyPolicy(MissingHostKeyPolicy):
    """Host key policy that validates against expected fingerprint.

    Rejects connections if the host key fingerprint doesn't match.
    """

    def __init__(self, expected_fingerprint: str) -> None:
        """Initialize with expected fingerprint (SHA256:... or MD5 hex)."""
        super().__init__()
        self.raw_expected = expected_fingerprint.strip()
        self.is_sha256 = self.raw_expected.upper().startswith("SHA256:")
        if self.is_sha256:
            self.expected = self.raw_expected.split(":", 1)[1].rstrip("=")
        else:
            self.expected = self.raw_expected.lower().replace(":", "")

    def missing_host_key(
        self,
        client: paramiko.SSHClient,
        hostname: str,
        key: PKey,
    ) -> None:
        """Verify host key fingerprint matches expected value."""
        if self.is_sha256:
            digest = hashlib.sha256(key.asbytes()).digest()
            actual = base64.b64encode(digest).decode("ascii").rstrip("=")
        else:
            actual = key.get_fingerprint().hex()
        if actual != self.expected:
            raise paramiko.SSHException(
                f"Host key fingerprint mismatch for {hostname}: "
                f"expected {self.raw_expected}, got {actual}"
            )
        if not self.is_sha256:
            logger.warning(
                "ssh_host_key_md5_deprecated",
                hostname=hostname,
                sha256_fingerprint=format_sha256_fingerprint(key),
                hint="Update UNIFI_SSH_HOST_KEY_FINGERPRINT to the SHA256 fingerprint",
            )
        logger.info(
            "ssh_host_key_verified",
            hostname=hostname,
            key_type=key.get_name(),
        )

# Log file paths by device type
LOG_PATHS = {
    DeviceType.UDM_PRO: [
        "/var/log/messages",
        "/mnt/data/log/daemon.log",
    ],
    DeviceType.SELF_HOSTED: [
        "/var/log/unifi/server.log",
        "/var/log/unifi/mongod.log",
    ],
}

# Default log paths when device type is unknown
DEFAULT_LOG_PATHS = [
    "/var/log/messages",
    "/var/log/syslog",
]


class SSHCollectionError(Exception):
    """Raised when SSH log collection fails."""

    def __init__(
        self,
        message: str,
        host: Optional[str] = None,
        cause: Optional[Exception] = None,
    ) -> None:
        self.message = message
        self.host = host
        self.cause = cause
        super().__init__(message)


class SSHLogCollector:
    """Collects logs from UniFi devices via SSH.

    Connects to the device, reads log files based on device type,
    and parses them into LogEntry objects.

    Example:
        >>> collector = SSHLogCollector(
        ...     host="192.168.1.1",
        ...     username="admin",
        ...     password="secret",
        ...     device_type=DeviceType.UDM_PRO,
        ... )
        >>> entries = collector.collect(max_lines=100)
    """

    def __init__(
        self,
        host: str,
        username: str,
        password: Optional[str] = None,
        device_type: Optional[DeviceType] = None,
        timeout: float = 30.0,
        port: int = 22,
        host_key_fingerprint: Optional[str] = None,
        key_path: Optional[str] = None,
        key_passphrase: Optional[str] = None,
    ) -> None:
        """Initialize SSH log collector.

        Args:
            host: Device hostname or IP address.
            username: SSH username.
            password: SSH password (optional if using key auth).
            device_type: Type of UniFi device (affects log paths).
            timeout: Command execution timeout in seconds.
            port: SSH port (default 22).
            host_key_fingerprint: Expected host key fingerprint (hex with colons).
                If provided, connection fails if fingerprint doesn't match.
                If not provided, connection proceeds with a warning.
            key_path: Path to SSH private key file for key-based auth.
            key_passphrase: Passphrase for encrypted private key.
        """
        self.host = host
        self.username = username
        self.password = password
        self.device_type = device_type
        self.timeout = timeout
        self.port = port
        self.host_key_fingerprint = host_key_fingerprint
        self.key_path = key_path
        self.key_passphrase = key_passphrase
        self._parser = LogParser()

    def collect(self, max_lines: int = 1000) -> List[LogEntry]:
        """Collect logs from the device via SSH.

        Connects to the device, reads log files, and parses entries.

        Args:
            max_lines: Maximum lines to read from each log file.

        Returns:
            List of LogEntry objects from all available log files.

        Raises:
            SSHCollectionError: Connection or command execution failed.
        """
        entries: List[LogEntry] = []
        log_paths = self._get_log_paths()

        logger.info(
            "ssh_collection_starting",
            host=self.host,
            device_type=self.device_type.value if self.device_type else "unknown",
            log_paths=log_paths,
        )

        try:
            client = self._connect()
            last_file_error: Optional[SSHCollectionError] = None
            any_succeeded = False
            try:
                for path in log_paths:
                    try:
                        lines = self._read_log_file(client, path, max_lines)
                        any_succeeded = True
                        if lines:
                            parsed = self._parser.parse_syslog_lines(lines)
                            entries.extend(parsed)
                            logger.debug(
                                "ssh_log_file_read",
                                path=path,
                                lines_read=len(lines.split("\n")),
                                entries_parsed=len(parsed),
                            )
                    except SSHCollectionError as e:
                        last_file_error = e
                        # Log file may not exist on this device type
                        logger.debug(
                            "ssh_log_file_skipped",
                            path=path,
                            reason=str(e),
                        )
            finally:
                client.close()

            if not any_succeeded and last_file_error is not None:
                raise last_file_error

        except SSHCollectionError:
            raise
        except Exception as e:
            raise SSHCollectionError(
                message=f"SSH collection failed: {e}",
                host=self.host,
                cause=e,
            ) from e

        logger.info(
            "ssh_collection_complete",
            host=self.host,
            total_entries=len(entries),
        )
        return entries

    def _get_log_paths(self) -> List[str]:
        """Get log file paths based on device type."""
        if self.device_type and self.device_type in LOG_PATHS:
            return LOG_PATHS[self.device_type]
        return DEFAULT_LOG_PATHS

    def _connect(self) -> paramiko.SSHClient:
        """Establish SSH connection to the device.

        Supports both password and key-based authentication.
        Key-based auth is preferred when key_path is provided.

        Returns:
            Connected SSH client.

        Raises:
            SSHCollectionError: Connection failed.
        """
        client = paramiko.SSHClient()
        try:
            client.load_system_host_keys()
        except Exception:
            pass

        # Use custom policy that logs warnings instead of blindly accepting
        # For strict validation, user can provide host_key_fingerprint
        if self.host_key_fingerprint:
            # Strict mode: reject if fingerprint doesn't match
            client.set_missing_host_key_policy(
                _FingerprintVerifyPolicy(self.host_key_fingerprint)
            )
        else:
            # Warning mode: log but allow connection for home network use
            client.set_missing_host_key_policy(WarningHostKeyPolicy())

        try:
            # Determine authentication method
            if self.key_path:
                # Key-based authentication
                logger.debug(
                    "ssh_connecting_with_key",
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
                # Password-based authentication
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
            logger.debug("ssh_connected", host=self.host, port=self.port)
            return client
        except paramiko.AuthenticationException as e:
            auth_method = "key" if self.key_path else "password"
            raise SSHCollectionError(
                message=f"SSH authentication failed ({auth_method})",
                host=self.host,
                cause=e,
            ) from e
        except paramiko.SSHException as e:
            raise SSHCollectionError(
                message=f"SSH connection error: {e}",
                host=self.host,
                cause=e,
            ) from e
        except Exception as e:
            raise SSHCollectionError(
                message=f"Failed to connect: {e}",
                host=self.host,
                cause=e,
            ) from e

    def _read_log_file(
        self,
        client: paramiko.SSHClient,
        path: str,
        max_lines: int,
    ) -> str:
        """Read log file content via SSH with timeout.

        Uses tail to read the last N lines to avoid reading huge files.
        Implements channel timeout to prevent hanging.

        Args:
            client: Connected SSH client.
            path: Path to log file.
            max_lines: Maximum lines to read.

        Returns:
            Log file content as string.

        Raises:
            SSHCollectionError: Command execution failed or timed out.
        """
        safe_lines = max(1, int(max_lines))
        command = f"tail -n {safe_lines} {shlex.quote(path)}"

        try:
            # Use exec_command with explicit timeout via channel
            stdin, stdout, stderr = client.exec_command(command, timeout=self.timeout)

            # Set channel timeout to prevent blocking forever
            channel = stdout.channel
            channel.settimeout(self.timeout)

            try:
                output = stdout.read().decode("utf-8", errors="replace")
                error_output = stderr.read().decode("utf-8", errors="replace")
                exit_status = channel.recv_exit_status()

                if exit_status != 0:
                    raise SSHCollectionError(
                        message=f"Command failed with exit {exit_status}: {error_output}",
                        host=self.host,
                    )

                return output

            except (TimeoutError, socket.timeout):
                raise SSHCollectionError(
                    message=f"Command timed out after {self.timeout}s: {command}",
                    host=self.host,
                )

        except SSHCollectionError:
            raise
        except Exception as e:
            raise SSHCollectionError(
                message=f"Failed to read {path}: {e}",
                host=self.host,
                cause=e,
            ) from e
