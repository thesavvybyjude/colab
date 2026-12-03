from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.shortcuts import render


def role_required(*roles):
    """Signed in and holding one of these roles (ops passes everything). Others get a plain 403."""

    def deco(view):
        @wraps(view)
        def inner(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if roles and not request.user.has_role(*roles):
                return render(request, "403.html", status=403)
            return view(request, *args, **kwargs)

        return inner

    return deco
