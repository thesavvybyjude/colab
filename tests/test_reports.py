"""Module 013 Reports + AI assistant: answers respect the asker's roles."""

import pytest
from django.urls import reverse

from access.services import enter
from reports.assistant import answer
from reports.facts import allowed_facts

pytestmark = pytest.mark.django_db


def test_assistant_reads_only_the_areas_the_asker_may_see(make_user, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    enter("A", "member")
    blessing = make_user("blessing", "reception")
    assert set(allowed_facts(blessing)) == {"occupancy", "inquiries"}
    text, areas, by_model = answer(blessing, "How many people are inside?")
    assert "1 people are inside" in text and not by_model
    text, _, _ = answer(blessing, "How much money did we collect this month?")
    assert "outside what your role can see" in text


def test_ops_sees_every_area(make_user):
    assert len(allowed_facts(make_user("halima", "ops"))) == 6


def test_the_model_only_gets_permitted_facts(make_user, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    seen = {}

    def fake(question, facts, key):
        seen.update(facts)
        return "ok"

    monkeypatch.setattr("reports.assistant._model_answer", fake)
    text, _, by_model = answer(make_user("peter", "network"), "How is the network?")
    assert by_model and set(seen) == {"network"}


def test_report_downloads_follow_roles(make_user, login):
    assert (
        login(make_user("samuel", "finance")).get(reverse("reports:download", args=["money"])).status_code
        == 200
    )
    assert (
        login(make_user("samuel2", "finance")).get(reverse("reports:download", args=["events"])).status_code
        == 403
    )
    assert login(make_user("lily", "host")).get(reverse("reports:home")).status_code == 403
