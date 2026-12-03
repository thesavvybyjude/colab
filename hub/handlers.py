from django.contrib.auth import get_user_model

from accounts.models import RoleGrant

from .models import Approval
from .services import audit, on_approve


@on_approve(Approval.Kind.ROLE)
def apply_role_change(approval, decider):
    p = approval.payload
    user = get_user_model().objects.get(pk=p["user_id"])
    if p["action"] == "grant":
        RoleGrant.objects.get_or_create(user=user, role=p["role"], defaults={"granted_by": decider})
    else:
        RoleGrant.objects.filter(user=user, role=p["role"]).delete()
    audit(
        decider,
        "role." + p["action"],
        approval.title,
        target=("user", user.pk),
        after={"roles": sorted(user.role_grants.values_list("role", flat=True))},
    )
