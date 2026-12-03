from hub.models import Approval
from hub.services import on_approve

from .models import Publication


@on_approve(Approval.Kind.POST)
def approved(approval, decider):
    Publication.objects.filter(pk=approval.payload["publication"]).update(status="approved")
