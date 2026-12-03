"""Modules 001 Identity and 012 Admin + audit: roles, approvals, the audit log and hub settings."""

import json

import pytest
from django.db import DatabaseError, IntegrityError, transaction
from django.urls import reverse

from hub.models import Approval, AuditLog
from hub.services import NotAllowed, audit, decide, request_approval, set_setting, setting

pytestmark = pytest.mark.django_db


def test_one_person_can_hold_several_roles(make_user):
    blessing = make_user("blessing", "reception", "media")
    assert blessing.has_role("reception") and blessing.has_role("media")
    assert not blessing.has_role("finance")


def test_ops_manager_passes_every_role_check(make_user):
    halima = make_user("halima", "ops")
    assert halima.has_role("finance") and halima.has_role("network")


def test_whoever_asks_cant_approve(make_user):
    halima, ada = make_user("halima", "ops"), make_user("ada", "ops")
    a = request_approval(
        "role",
        halima,
        "Give Reception role to Musa",
        payload={"user_id": ada.pk, "role": "reception", "action": "grant"},
    )
    with pytest.raises(NotAllowed):
        decide(a, halima, True)
    decide(a, ada, True)
    assert ada.role_grants.filter(role="reception").exists()


def test_the_database_refuses_a_self_approval_too(make_user):
    halima = make_user("halima", "ops")
    a = request_approval("role", halima, "x")
    a.decided_by = halima
    with pytest.raises(IntegrityError), transaction.atomic():
        a.save()


def test_audit_log_cant_be_edited_or_deleted(make_user):
    entry = audit(make_user("halima", "ops"), "test", "Something happened")
    with pytest.raises(DatabaseError), transaction.atomic():
        AuditLog.objects.filter(pk=entry.pk).update(summary="changed")
    with pytest.raises(DatabaseError), transaction.atomic():
        AuditLog.objects.filter(pk=entry.pk).delete()
    assert AuditLog.objects.get(pk=entry.pk).summary == "Something happened"


def test_role_change_from_people_screen_waits_for_a_second_admin(make_user, login):
    halima, ada, musa = make_user("halima", "ops"), make_user("ada", "ops"), make_user("musa")
    c = login(halima)
    c.post(
        reverse("hub:person", args=[musa.pk]),
        {"role": "reception", "action": "grant", "reason": "New front desk"},
    )
    assert not musa.role_grants.exists()
    a = Approval.objects.get()
    resp = c.get(reverse("hub:approvals"))
    assert "someone else decides" in resp.content.decode()
    c = login(ada)
    c.post(reverse("hub:approvals"), {"approval": a.pk, "action": "approve"})
    assert musa.role_grants.filter(role="reception").exists()
    assert AuditLog.objects.filter(action="role.grant").exists()


def test_other_roles_cant_open_ops_screens(make_user, login):
    c = login(make_user("lily", "host"))
    for name in ["hub:people", "hub:audit", "hub:settings", "hub:today"]:
        assert c.get(reverse(name)).status_code == 403
    c = login(make_user("halima", "ops"))
    for name in ["hub:people", "hub:audit", "hub:settings", "hub:today", "hub:approvals"]:
        assert c.get(reverse(name)).status_code == 200


def test_settings_changes_are_audited(make_user):
    halima = make_user("halima", "ops")
    assert setting("safe_occupancy") == 120
    set_setting("safe_occupancy", 90, halima)
    assert setting("safe_occupancy") == 90
    assert AuditLog.objects.filter(action="setting.changed").count() == 1


def test_sidebar_shows_only_your_roles(make_user, login):
    c = login(make_user("peter", "network"))
    html = c.get(reverse("me:profile")).content.decode()
    assert "Network health" in html or "IT and network" in html or "Profile" in html
    assert "Audit log" not in html


def test_after_sign_in_each_role_lands_on_its_own_screen(make_user, login):
    assert login(make_user("halima", "ops")).get(reverse("after_login")).url == reverse("hub:today")


def test_download_my_data_and_delete_my_account(make_user, login):
    amaka = make_user("amaka", "member", phone="+2348031234567", email="amaka@example.com")
    c = login(amaka)
    data = json.loads(c.get(reverse("me:export")).content)
    assert data["account"]["phone"] == "+2348031234567"
    c.post(reverse("me:delete"), {"confirm": "DELETE"})
    amaka.refresh_from_db()
    assert not amaka.is_active and amaka.phone == "" and amaka.email == ""
