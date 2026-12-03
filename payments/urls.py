from django.urls import path

from . import views

app_name = "payments"
urlpatterns = [
    path("pay/<str:ref>/", views.start, name="start"),
    path("pay/<str:ref>/done/", views.done, name="done"),
    path("pay/test/<str:ref>/", views.test_checkout, name="test_checkout"),
    path("pay/webhook/paystack/", views.paystack_webhook, name="webhook_paystack"),
    path("finance/", views.orders, name="orders"),
    path("finance/refunds/", views.refunds, name="refunds"),
    path("finance/refund/<str:ref>/", views.refund_new, name="refund_new"),
    path("finance/reconcile/", views.reconcile_view, name="reconcile"),
    path("finance/ledger/", views.ledger, name="ledger"),
    path("desk/payment/", views.cash, name="cash"),
]
