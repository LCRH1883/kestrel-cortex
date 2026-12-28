"""Session authentication and a one-time, local owner setup."""

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model, login, logout, update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle

from caseorg_core.platform.loopback import is_loopback_request


class Credentials(serializers.Serializer):
    username = serializers.CharField(max_length=150, validators=[UnicodeUsernameValidator()])
    password = serializers.CharField(trim_whitespace=False, max_length=4096, write_only=True)


class PasswordChange(serializers.Serializer):
    current_password = serializers.CharField(trim_whitespace=False, max_length=4096, write_only=True)
    new_password = serializers.CharField(trim_whitespace=False, max_length=4096, write_only=True)


class PasswordThrottle(UserRateThrottle):
    scope = "sign_in"


class SignInThrottle(AnonRateThrottle):
    scope = "sign_in"


def session_data(user):
    if user.is_authenticated:
        return {"authenticated": True, "username": user.get_username(), "needs_setup": False}
    return {"authenticated": False, "needs_setup": not get_user_model().objects.exists()}


@never_cache
@api_view(["GET"])
@permission_classes([AllowAny])
@ensure_csrf_cookie
def session(request):
    return Response(session_data(request.user))


@never_cache
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([SignInThrottle])
@csrf_protect
def sign_in(request):
    fields = Credentials(data=request.data)
    fields.is_valid(raise_exception=True)
    user = authenticate(request, **fields.validated_data)
    if user is None:
        return Response({"detail": "Incorrect username or password."}, status=400)
    login(request, user)
    return Response(session_data(user))


@never_cache
@api_view(["POST"])
def sign_out(request):
    logout(request)
    return Response({"authenticated": False, "needs_setup": False})


@never_cache
@api_view(["POST"])
@throttle_classes([PasswordThrottle])
def change_password(request):
    fields = PasswordChange(data=request.data)
    fields.is_valid(raise_exception=True)
    user = request.user
    if not user.check_password(fields.validated_data["current_password"]):
        return Response({"detail": "Your current password is incorrect."}, status=400)
    try:
        validate_password(fields.validated_data["new_password"], user=user)
    except ValidationError as exc:
        return Response({"detail": " ".join(exc.messages)}, status=400)
    user.set_password(fields.validated_data["new_password"])
    user.save(update_fields=["password"])
    # Every other signed-in session stops working. This one stays open.
    update_session_auth_hash(request, user)
    return Response(session_data(user))


@never_cache
@api_view(["POST"])
@permission_classes([AllowAny])
@csrf_protect
def owner_setup(request):
    if not settings.CASEORG_SETUP_ALLOW_REMOTE and not is_loopback_request(request):
        return Response({"detail": "Create the owner account on this computer."}, status=403)
    fields = Credentials(data=request.data)
    fields.is_valid(raise_exception=True)
    username, password = fields.validated_data["username"], fields.validated_data["password"]
    user_model = get_user_model()
    try:
        validate_password(password, user=user_model(username=username))
    except ValidationError as exc:
        return Response({"detail": " ".join(exc.messages)}, status=400)

    with transaction.atomic():
        # Hold first-owner setup across concurrent requests before checking the initially empty account table.
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [7_026_122_601])
        if user_model.objects.exists():
            return Response({"detail": "An owner account already exists. Sign in instead."}, status=409)
        user = user_model.objects.create_user(username=username, password=password)
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return Response(session_data(user), status=201)
