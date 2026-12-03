"""Module 010 Publishing."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from events.models import Event, Space
from publishing import graphics
from publishing.models import Publication

pytestmark = pytest.mark.django_db


@pytest.fixture
def event():
    start = timezone.now() + timedelta(days=5)
    return Event.objects.create(
        title="Jos Design Jam",
        description="x",
        space=Space.objects.create(name="Main hall"),
        start=start,
        end=start + timedelta(hours=3),
        host_name="Lily",
        status="approved",
    )


def test_the_graphic_fills_itself_in_from_the_event(make_user, login, event):
    c = login(make_user("kemi", "media"))
    resp = c.get(reverse("publishing:event", args=[event.pk]))
    p = Publication.objects.get()
    assert resp.url == reverse("publishing:open", args=[p.pk])
    page = c.get(resp.url).content.decode()
    assert "Jos Design Jam" in page and "<svg" in page and "Main hall" in graphics.svg(p, "story")
    assert "Jos Design Jam" in p.caption


def test_titles_are_escaped_in_the_graphic(event):
    event.title = "R&D <night>"
    event.save()
    p = Publication(event=event, caption="x", channels=[])
    assert "R&amp;D &lt;night&gt;" in graphics.svg(p)


def test_posts_need_an_event_manager_other_than_the_author(make_user, login, event):
    kemi = make_user("kemi", "media", "events")
    c = login(kemi)
    c.get(reverse("publishing:event", args=[event.pk]))
    p = Publication.objects.get()
    form = {"style": "bold", "caption": p.caption, "channels": ["ig_post", "whatsapp"]}
    c.post(reverse("publishing:open", args=[p.pk]), {**form, "action": "submit"})
    c.post(reverse("publishing:open", args=[p.pk]), {"action": "approve"})
    p.refresh_from_db()
    assert p.status == "pending"
    login(make_user("ada", "events")).post(reverse("publishing:open", args=[p.pk]), {"action": "approve"})
    p.refresh_from_db()
    assert p.status == "approved"
    c = login(kemi)
    for ch in ["ig_post", "whatsapp"]:
        c.post(
            reverse("publishing:open", args=[p.pk]),
            {"action": "posted", "channel": ch, "url": "https://instagram.com/p/x"},
        )
    p.refresh_from_db()
    assert p.status == "posted" and set(p.posted) == {"ig_post", "whatsapp"}


def test_publicity_is_for_media_and_event_managers(make_user, login, event):
    assert login(make_user("samuel", "finance")).get(reverse("publishing:home")).status_code == 403
    assert login(make_user("ada", "events")).get(reverse("publishing:schedule")).status_code == 200
