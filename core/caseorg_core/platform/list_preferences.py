"""Private list preferences. Keys and values are opaque UI state, never query permissions."""

from django.db import transaction
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import ListPreference


@never_cache
@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
def list_preferences(request):
    prefs = ListPreference.objects.filter(user=request.user)
    if request.method == "GET":
        return Response(dict(prefs.values_list("key", "value")))

    body = request.data
    if not isinstance(body, dict) or body.get("username") != request.user.get_username():
        return Response({"detail": "Sign-in changed. Reload before saving list settings."}, status=403)
    changes = body.get("changes")
    if not isinstance(changes, dict) or len(changes) > 100:
        return Response({"detail": "Invalid list settings."}, status=400)
    for key, value in changes.items():
        if (not key.startswith("list:") or len(key) > 500 or "\x00" in key or
                (value is not None and (not isinstance(value, str) or len(value) > 16384 or "\x00" in value))):
            return Response({"detail": "Invalid list setting."}, status=400)
    with transaction.atomic():
        for key, value in sorted(changes.items()):
            if value is None:
                prefs.filter(key=key).delete()
            else:
                ListPreference.objects.update_or_create(user=request.user, key=key, defaults={"value": value})
    return Response({"saved": True})
