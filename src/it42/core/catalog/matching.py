"""Private Core recommendations. Literenare ranks only the current user's candidate calls."""

import hashlib
import json
import logging
import math
import uuid
from datetime import timedelta
from http.client import HTTPConnection
from typing import Any

from django.conf import settings
from django.contrib.auth.signals import user_logged_in
from django.db import transaction
from django.dispatch import receiver
from django.utils import timezone

from it42.common.heartbeat import beat
from it42.common.statuses import ENDED_BEFORE_REVIEW
from it42.core.accounts.models import User
from it42.core.applications.models import ApplicationCopy, ApplicationDraft
from it42.core.profiles.models import (
    AcademicTitle,
    AssociateProfessorship,
    Award,
    AwardedGrant,
    BasicEducation,
    Employment,
    IntellectualProperty,
    OtherMerit,
    PostdocPeriod,
    Profile,
    Publication,
    ResearchEducation,
    ResearchExchange,
    Supervision,
)

from .models import GrantSuggestions, PublicGrant

log = logging.getLogger(__name__)
MIN_SCORE = 0.60
BATCH = 16
LEASE = timedelta(minutes=3)


def research_summary(user_id: int) -> dict:
    """Select bounded research fields explicitly, including only saved CV entries."""
    p = (
        Profile.objects.only(
            "pk", "academic_title", "other_academic_title", "bio", "research_areas"
        )
        .filter(user_id=user_id)
        .first()
    )
    if p is None:
        return {}
    title = (
        p.other_academic_title
        if p.academic_title == "other"
        else dict(AcademicTitle.choices).get(p.academic_title, "")
    )
    profile = {
        "academic_title": title.strip(),
        "bio": p.bio.strip()[:1600],
        "research_areas": [
            s.strip()[:100] for s in p.research_areas if isinstance(s, str) and s.strip()
        ][:30],
    }
    sections = (
        (Employment, ("employer", "department", "position", "other_position")),
        (BasicEducation, ("degree", "subject", "university", "year")),
        (ResearchEducation, ("kind", "subject", "university", "degree_date", "thesis_title")),
        (PostdocPeriod, ("host", "subject")),
        (ResearchExchange, ("host", "subject")),
        (AssociateProfessorship, ("university", "subject", "year")),
        (AwardedGrant, ("project_title", "funder")),
        (Award, ("award", "issuer")),
        (IntellectualProperty, ("title",)),
        (Supervision, ("supervisor_university", "supervised_type", "role")),
        (OtherMerit, ("title",)),
        (Publication, ("title",)),
    )
    for model, fields in sections:
        rows = model.objects.filter(profile=p).order_by("sort_order", "pk").values(*fields)[:6]
        profile[model._meta.model_name] = [
            {k: str(v).strip()[:150] for k, v in row.items() if v}
            for row in rows
            if any(row.values())
        ]
    return {k: v for k, v in profile.items() if v}


def candidates(user_id: int) -> dict[str, PublicGrant]:
    """Apply Core's submission deadline and reapplication rules to this applicant."""
    applied = ApplicationCopy.objects.filter(user_id=user_id).exclude(
        status__in=ENDED_BEFORE_REVIEW
    )
    drafts = ApplicationDraft.objects.filter(user_id=user_id)
    now = timezone.now()
    calls = PublicGrant.objects.filter(
        status=PublicGrant.Status.OPEN, deadline__gte=timezone.localdate()
    )
    calls = calls.exclude(pk__in=applied.values("grant_id")).exclude(
        pk__in=drafts.values("grant_id")
    )
    return {
        f"{g.org_slug}/{g.grant_public_id}": g
        for g in calls.defer("form_schema").order_by("pk")
        if now < g.closes_at()
    }


def inputs(user_id: int) -> tuple[str, dict, dict[str, PublicGrant], list[dict]]:
    """Hash the same stable, allowlisted content that the worker will actually submit."""
    profile = research_summary(user_id)
    calls = candidates(user_id) if profile else {}
    grants = [
        {"id": key, "title": g.title, "funder": g.org_name, "description": g.description}
        for key, g in calls.items()
    ]
    # Previous workers cached only the first four matches. Recompute those rankings on access.
    encoded = json.dumps(
        ["all-matches", settings.GRANT_MATCHING_VERSION, profile, grants], sort_keys=True
    )
    return hashlib.sha256(encoded.encode()).hexdigest(), profile, calls, grants


@transaction.atomic
def suggestions(user_id: int) -> tuple[list[PublicGrant], bool]:
    """Coalesce sign-in and home requests, and resolve rankings against live Core data."""
    if not settings.GRANT_MATCHING_ENABLED:
        return [], False
    User.objects.select_for_update().only("pk").get(pk=user_id)
    fingerprint, _, calls, _ = inputs(user_id)
    if not calls:
        GrantSuggestions.objects.filter(user_id=user_id).delete()
        return [], False
    job, created = GrantSuggestions.objects.get_or_create(
        user_id=user_id, defaults={"fingerprint": fingerprint, "available_at": timezone.now()}
    )
    if not created and job.fingerprint != fingerprint:
        job.fingerprint, job.available_at = fingerprint, timezone.now()
        job.matches, job.lease, job.attempts = [], None, 0
        job.save()
    return [calls[key] for key, _ in job.matches if key in calls], job.available_at is not None


@receiver(user_logged_in, sender=User)
def schedule_login(sender: object, user: User, **kwargs: Any) -> None:
    """Schedule checks even when SAML redirects to a page other than home."""
    suggestions(user.pk)


def score_batch(profile: dict, grants: list[dict]) -> list[tuple[str, float]]:
    """Call the isolated API with a bounded timeout and validate returned scores and IDs."""
    if not settings.GRANT_MATCHING_KEY:
        raise ValueError("Missing matching credential")
    client = HTTPConnection("literenare", 8080, timeout=90)
    try:
        client.request(
            "POST",
            "/v1/grants/match",
            json.dumps({"profile": profile, "grants": grants, "top_k": len(grants)}),
            {"Content-Type": "application/json", "X-API-Key": settings.GRANT_MATCHING_KEY},
        )
        response = client.getresponse()
        if response.status != 200:
            raise ValueError(f"Matching HTTP status {response.status}")
        data = json.loads(response.read(65537))
    finally:
        client.close()
    if data["considered"] != len(grants) or not isinstance(data["matches"], list):
        raise ValueError("Incomplete matching response")
    ids = {g["id"] for g in grants}
    scores = {}
    for row in data["matches"]:
        key, score = row["grant_id"], row["probability"]
        if key not in ids or type(score) not in (int, float) or not math.isfinite(score):
            raise ValueError("Invalid match")
        if not 0 <= score <= 1:
            raise ValueError("Invalid match score")
        if score >= MIN_SCORE and row.get("gated_by") == []:
            scores[key] = score
    return list(scores.items())


def run_next() -> bool:
    """Claim a due job. Conditional writes fence off interrupted or superseded workers."""
    with transaction.atomic():
        job = (
            GrantSuggestions.objects.select_for_update(skip_locked=True)
            .filter(available_at__lte=timezone.now())
            .order_by("available_at", "pk")
            .first()
        )
        if job is None:
            return False
        job.lease, job.available_at = uuid.uuid4(), timezone.now() + LEASE
        job.save(update_fields=["lease", "available_at"])
    owned = GrantSuggestions.objects.filter(pk=job.pk, lease=job.lease)
    try:
        fingerprint, profile, _, grants = inputs(job.user_id)
        if fingerprint != job.fingerprint:
            suggestions(job.user_id)
            return True
        scores = []
        for i in range(0, len(grants), BATCH):
            if not owned.update(available_at=timezone.now() + LEASE):
                return True
            beat("match")
            scores.extend(score_batch(profile, grants[i : i + BATCH]))
        # Refresh against edits and closing times that passed while JeV was running.
        suggestions(job.user_id)
        scores.sort(key=lambda pair: (-pair[1], pair[0]))
        owned.update(matches=scores, available_at=None, lease=None, attempts=0)
    except Exception as exc:
        # Never log response bodies or upstream exception messages containing profile data.
        log.warning("Grant matching job %s failed (%s)", job.pk, type(exc).__name__)
        delay = min(3600, 15 * 2 ** min(job.attempts, 8))
        owned.update(
            attempts=job.attempts + 1,
            lease=None,
            available_at=timezone.now() + timedelta(seconds=delay),
        )
    return True
