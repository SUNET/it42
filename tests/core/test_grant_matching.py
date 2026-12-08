"""Exercise Core's login, worker and private results view together."""

import uuid
from datetime import time, timedelta
from unittest.mock import Mock

import pytest
from django.test import Client
from django.utils import timezone

from it42.common.statuses import ApplicationStatus
from it42.core.applications.models import ApplicationCopy, ApplicationDraft
from it42.core.catalog import matching
from it42.core.catalog.models import GrantSuggestions
from it42.core.profiles.models import Profile, Publication

pytestmark = pytest.mark.django_db
RESULT = "/my/recommended-calls/"


@pytest.fixture(autouse=True)
def enable(settings):
    settings.GRANT_MATCHING_ENABLED = True
    settings.GRANT_MATCHING_KEY = "test"


def test_login_profile_edit_and_private_results(client, a2, make_user, make_grant, monkeypatch):
    """An approved publication enables suggestions without exporting its authors or identifiers."""
    grant = make_grant()
    profile = Profile.objects.create(
        user=a2, first_name="private", phone="secret", orcid_person={"raw": 1}
    )
    client.force_login(a2)
    assert not GrantSuggestions.objects.exists()
    Publication.objects.create(profile=profile, title="Radio", authors=["private"], doi="secret")
    assert client.get("/").context["match_pending"]
    scored = Mock(return_value=[(f"o1/{grant.grant_public_id}", 0.9)])
    monkeypatch.setattr(matching, "score_batch", scored)
    assert matching.run_next()
    assert scored.call_args.args[0] == {"publication": [{"title": "Radio"}]}
    assert grant.title in client.get(RESULT).content.decode()
    assert list(client.get("/").context["matches"]) == [grant]
    client.force_login(a2)
    assert not matching.run_next()
    other = Client()
    other.force_login(make_user("other"))
    assert not other.get(RESULT).content.strip()
    assert grant.title not in other.get("/my/possible-calls/").content.decode()
    assert Client().get(RESULT).status_code == 302


def test_candidates_and_stale_results(client, a2, make_grant, monkeypatch):
    Profile.objects.create(user=a2, research_areas=["Radio"])
    first = make_grant()
    second = make_grant("o2", grant_public_id=first.grant_public_id)
    make_grant(status="closed")
    make_grant(deadline=timezone.localdate(), deadline_time=time.min)
    ApplicationDraft.objects.create(user=a2, grant=make_grant())
    app = ApplicationCopy.objects.create(
        user=a2,
        grant=make_grant(),
        public_id=uuid.uuid4(),
        org_slug="o1",
        submitted_at=timezone.now(),
    )
    client.force_login(a2)
    assert len(matching.candidates(a2.pk)) == 2
    app.status = ApplicationStatus.RO_DECLINED
    app.save()
    assert len(matching.candidates(a2.pk)) == 3

    def obsolete(profile, grants):
        first.status = "closed"
        first.save()
        return [(f"o1/{first.grant_public_id}", 1)]

    client.get("/")
    monkeypatch.setattr(matching, "score_batch", obsolete)
    assert matching.run_next()
    assert GrantSuggestions.objects.get().matches == []
    assert client.get("/").context["match_pending"]
    assert list(matching.candidates(a2.pk).values()) == [second, app.grant]


def test_retries_interrupted_jobs_and_caches_empty(client, a2, make_grant, monkeypatch):
    Profile.objects.create(user=a2, bio="Radio")
    make_grant()
    client.force_login(a2)
    monkeypatch.setattr(matching, "score_batch", Mock(side_effect=TimeoutError))
    assert matching.run_next()
    assert not matching.run_next()
    assert client.get("/").status_code == 200
    GrantSuggestions.objects.update(
        available_at=timezone.now() - timedelta(seconds=1), lease=uuid.uuid4()
    )
    monkeypatch.setattr(matching, "score_batch", Mock(return_value=[]))
    assert matching.run_next()
    assert not client.get("/").context["match_pending"]
    assert not matching.run_next()


def test_score_validation(monkeypatch):
    """Include the threshold itself, reject unrelated IDs and ignore gated candidates."""
    import json

    conn = Mock()
    monkeypatch.setattr(matching, "HTTPConnection", Mock(return_value=conn))
    response = conn.getresponse.return_value
    response.status = 200
    rows = [
        {"grant_id": k, "probability": p, "gated_by": g}
        for k, p, g in [("a", 0.5999, []), ("b", 0.6, []), ("c", 0.99, ["eligibility"])]
    ]
    grants = [{"id": row["grant_id"]} for row in rows]
    response.read.return_value = json.dumps({"matches": rows, "considered": 3})
    assert matching.score_batch({}, grants) == [("b", 0.6)]
    assert json.loads(conn.request.call_args.args[2])["top_k"] == len(grants)
    rows[0]["grant_id"] = "example"
    response.read.return_value = json.dumps({"matches": rows, "considered": 3})
    with pytest.raises(ValueError, match="Invalid match"):
        matching.score_batch({}, grants)


def test_global_top_four_after_batching(client, a2, make_grant, monkeypatch):
    """A high-scoring call in a later batch must outrank earlier calls."""
    Profile.objects.create(user=a2, academic_title="researcher")
    grants = [make_grant(title=f"Opportunity {i}") for i in range(6)]
    monkeypatch.setattr(matching, "BATCH", 2)

    def ranked_batch(profile, batch):
        return [(g["id"], 0.60 + int(g["title"].split()[-1]) / 20) for g in batch]

    monkeypatch.setattr(matching, "score_batch", ranked_batch)
    client.force_login(a2)
    assert matching.run_next()
    assert client.get("/").context["matches"] == list(reversed(grants[2:]))
    for suffix in ("", "?fragment=1"):
        path = "/my/possible-calls/" + suffix
        response = client.get(path)
        assert response.context["matches"] == list(reversed(grants))
        assert all(grant.title in response.content.decode() for grant in grants)
        assert Client().get(path).status_code == 302
    preview = client.get(RESULT).content.decode()
    assert grants[0].title not in preview and "/my/possible-calls/" in preview
    ApplicationDraft.objects.create(user=a2, grant=grants[-1])
    assert grants[-1].title not in client.get(RESULT).content.decode()


def test_no_open_calls_never_contacts_sample_store(client, a2, make_grant, monkeypatch):
    Profile.objects.create(user=a2, bio="Physics")
    make_grant(status="closed")
    score = Mock()
    monkeypatch.setattr(matching, "score_batch", score)
    client.force_login(a2)
    assert not client.get("/").context["match_pending"]
    assert not matching.run_next()
    score.assert_not_called()


def test_possible_calls_rebuilds_an_old_preview_cache(client, a2, make_grant, settings):
    """Existing accounts with a completed four-result cache must get a full ranking."""
    import hashlib
    import json

    Profile.objects.create(user=a2, bio="Clinical research")
    make_grant()
    client.force_login(a2)
    _, profile, _, grants = matching.inputs(a2.pk)
    old_payload = json.dumps([settings.GRANT_MATCHING_VERSION, profile, grants], sort_keys=True)
    GrantSuggestions.objects.filter(user=a2).update(
        fingerprint=hashlib.sha256(old_payload.encode()).hexdigest(), available_at=None
    )
    page = client.get("/my/possible-calls/")
    assert page["X-Match-Pending"] == "1"
    assert 'data-url="/my/possible-calls/?fragment=1"' in page.content.decode()
    GrantSuggestions.objects.filter(user=a2).update(available_at=None)
    fragment = client.get("/my/possible-calls/?fragment=1")
    assert fragment["X-Match-Pending"] == "0"
    assert "No matching calls" in fragment.content.decode()
