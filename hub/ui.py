"""Small helpers that build table cells and tags for the generic staff pages."""

from django.shortcuts import render
from django.utils.html import format_html
from django.utils.timezone import localtime


def tag(text, kind=""):
    return format_html('<span class="tag {}">{}</span>', kind, text)


def link(text, url):
    return format_html('<a href="{}">{}</a>', url, text)


def naira(kobo):
    if kobo is None:
        return "—"
    value = kobo / 100
    return f"₦{value:,.0f}" if value == int(value) else f"₦{value:,.2f}"


def when(dt, fmt="%d %b %H:%M"):
    return localtime(dt).strftime(fmt).lstrip("0") if dt else "—"


def page(request, title, **ctx):
    return render(request, "hub/page.html", {"title": title, **ctx})


def form_page(request, title, form, **ctx):
    return render(request, "hub/form.html", {"title": title, "form": form, **ctx})


def post_button(request, url, label, style="secondary", name="", value=""):
    """A one-click POST form for table rows (CSRF token included)."""
    from django.middleware.csrf import get_token

    return format_html(
        '<form method="post" action="{}" class="inline-form"><input type="hidden" name="csrfmiddlewaretoken" value="{}">'
        '<button type="submit" class="{}" name="{}" value="{}">{}</button></form>',
        url,
        get_token(request),
        style,
        name,
        value,
        label,
    )
