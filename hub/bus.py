"""The event bus between modules. Senders never import listeners; listeners connect in their AppConfig.ready."""

from django.dispatch import Signal

presence_entered = Signal()  # session
presence_exited = Signal()  # session
visitor_signed_in = Signal()  # visitor_pass
payment_confirmed = Signal()  # order
payment_refunded = Signal()  # refund
membership_activated = Signal()  # membership
ticket_checked_in = Signal()  # registration
enrollment_created = Signal()  # enrolment
event_approved = Signal()  # event
