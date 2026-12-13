"""Finding model for analysis results."""

from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .enums import Category, Severity

# Module-level constant for recurring threshold (5+ occurrences)
RECURRING_THRESHOLD: int = 5


class Finding(BaseModel):
    """Represents an analysis finding from UniFi log analysis.

    A finding is a detected issue, anomaly, or noteworthy event that
    links back to one or more source log entries.
    """

    model_config = ConfigDict(
        from_attributes=True,
        json_encoders={
            datetime: lambda v: v.isoformat(),
            UUID: str,
        },
    )

    id: UUID = Field(default_factory=uuid4, description="Unique identifier for this finding")
    severity: Severity = Field(..., description="Severity level (low, medium, severe)")
    category: Category = Field(..., description="Category of the finding")
    title: str = Field(..., description="Short description like 'Failed Login Attempt'")
    description: str = Field(..., description="Detailed plain-English explanation")
    remediation: Optional[str] = Field(
        default=None, description="Step-by-step fix for severe issues"
    )
    source_log_ids: List[UUID] = Field(
        default_factory=list, description="Links to LogEntry.id that triggered this finding"
    )
    occurrence_count: int = Field(default=1, description="Count for deduplication")
    first_seen: datetime = Field(..., description="When first occurrence was detected")
    last_seen: datetime = Field(..., description="When most recent occurrence was detected")
    device_mac: Optional[str] = Field(
        default=None, description="MAC address if finding relates to specific device"
    )
    device_name: Optional[str] = Field(default=None, description="Human-readable device name")
    metadata: Dict[str, Any] = Field(
        default_factory=dict, description="Extensibility field for additional data"
    )

    @field_validator("last_seen")
    @classmethod
    def last_seen_after_first_seen(cls, v: datetime, info) -> datetime:
        """Validate that last_seen >= first_seen."""
        first_seen = info.data.get("first_seen")
        if first_seen is not None and v < first_seen:
            raise ValueError("last_seen must be >= first_seen")
        return v

    def add_occurrence(self, log_id: UUID, timestamp: datetime) -> None:
        """Record an additional occurrence of this finding.

        Increments the occurrence count, updates last_seen if the timestamp
        is more recent, and appends the log_id to source_log_ids.

        Args:
            log_id: UUID of the LogEntry that triggered this occurrence
            timestamp: When the occurrence was detected
        """
        if log_id not in self.source_log_ids:
            self.source_log_ids.append(log_id)
            self.occurrence_count += 1
        if timestamp < self.first_seen:
            self.first_seen = timestamp
        if timestamp > self.last_seen:
            self.last_seen = timestamp

    @property
    def is_actionable(self) -> bool:
        """Check if this finding requires immediate action.

        A finding is actionable if it has SEVERE severity and
        a remediation recommendation is provided.

        Returns:
            True if severity is SEVERE and remediation exists
        """
        return self.severity == Severity.SEVERE and self.remediation is not None

    @property
    def is_recurring(self) -> bool:
        """Check if this finding is recurring (5+ occurrences).

        A finding is recurring when the same issue has been observed
        multiple times within the deduplication window. This is informational
        and does not escalate severity.

        Returns:
            True if occurrence_count >= RECURRING_THRESHOLD
        """
        return self.occurrence_count >= RECURRING_THRESHOLD

    def format_occurrence_summary(self) -> str:
        """Format a human-readable occurrence summary.

        Returns a string showing how many times the issue occurred
        and the time range in a user-friendly format.

        Format: "Occurred N times (first: H:MM AM/PM, last: H:MM AM/PM)"
        For single occurrences: "Occurred 1 time at H:MM AM/PM"

        Returns:
            Formatted occurrence summary string
        """
        first_time = self.first_seen.strftime("%-I:%M %p")
        last_time = self.last_seen.strftime("%-I:%M %p")

        if self.occurrence_count == 1:
            return f"Occurred 1 time at {first_time}"

        summary = f"Occurred {self.occurrence_count} times (first: {first_time}, last: {last_time})"
        if self.is_recurring:
            summary += " [Recurring]"
        return summary
