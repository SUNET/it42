from datetime import date, datetime, time

from django.db import models
from django.utils import timezone


def closes_at(deadline: date, deadline_time: time | None) -> datetime:
    """When applications stop being accepted: the deadline day at ``deadline_time`` in the
    site's time zone, or the end of that day when the org gave no time."""
    at = deadline_time if deadline_time is not None else time.max
    return timezone.make_aware(datetime.combine(deadline, at))


class PublicGrant(models.Model):
    """The core's copy of a grant an org has published."""

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CLOSED = "closed", "Closed"

    org_slug = models.SlugField(max_length=16)
    org_name = models.CharField(max_length=100)
    grant_public_id = models.UUIDField()
    title = models.CharField(max_length=200)
    description = models.TextField()
    deadline = models.DateField()
    # Time of day the call closes (orgs publishing before this existed send none).
    deadline_time = models.TimeField(null=True, blank=True)
    form_schema = models.JSONField(default=list)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.OPEN)
    published_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["deadline", "title"]
        constraints = [
            models.UniqueConstraint(
                fields=["org_slug", "grant_public_id"], name="unique_grant_per_org"
            )
        ]

    def __str__(self) -> str:
        return f"{self.title} ({self.org_name})"

    def closes_at(self) -> datetime:
        """The moment this call stops accepting applications (see ``closes_at`` above)."""
        return closes_at(self.deadline, self.deadline_time)


class GrantSuggestions(models.Model):
    """Latest requested inputs, worker lease and ranking for a single Core account."""

    user = models.OneToOneField("core_accounts.User", on_delete=models.CASCADE)
    user_id: int
    fingerprint = models.CharField(max_length=64)
    # NULL means completed. A worker moves this into the future while it owns the lease.
    available_at = models.DateTimeField(null=True, db_index=True)
    lease = models.UUIDField(null=True)
    attempts = models.PositiveIntegerField(default=0)
    matches = models.JSONField(default=list)

    def __str__(self) -> str:
        return f"Grant suggestions for Core user {self.user_id}"
