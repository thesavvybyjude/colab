from django import template

from hub.ui import naira as _naira

register = template.Library()


@register.filter
def naira(kobo):
    """Kobo to a naira label: 2500000 -> ₦25,000."""
    return _naira(kobo)
