from hub.models import Approval
from hub.services import audit, on_approve

from .models import Order, Refund


@on_approve(Approval.Kind.REFUND)
def approve_refund_or_cash(approval, decider):
    if "refund" in approval.payload:
        from .services import pay_refund

        pay_refund(
            Refund.objects.get(pk=approval.payload["refund"]), decider, f"approved by {decider.display_name}"
        )
    elif "cash_order" in approval.payload:
        Order.objects.filter(reference=approval.payload["cash_order"]).update(needs_confirmation=False)
        audit(
            decider,
            "payment.cash_confirmed",
            f"{decider.display_name} confirmed {approval.payload['cash_order']}",
        )
