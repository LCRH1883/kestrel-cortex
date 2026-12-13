"""Microsoft Graph authentication and encrypted, server-local credential storage."""

import base64
import json
import os
import time
import uuid

import msal
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils.crypto import salted_hmac
from requests.exceptions import RequestException

from .base import ConnectorError, resolve_secret

RECONNECT = "Reconnect this Microsoft account and try again."


def _cipher():
    key = os.environ.get("CORRESPONDENCE_GRAPH_TOKEN_KEY")
    if key is None and getattr(settings, "CASEORG_MODE", "server") == "desktop":
        key_file = settings.DATA_DIR / "graph-token.key"
        try:
            key = key_file.read_bytes().strip()
        except FileNotFoundError:
            digest = salted_hmac("caseorg.correspondence.graph", "", algorithm="sha256").digest()
            key = base64.urlsafe_b64encode(digest)
        except OSError as exc:
            raise ConnectorError("Could not read the local Microsoft credential key.",
                                 status_code=400) from exc
    if key is None:
        raise ConnectorError("Set CORRESPONDENCE_GRAPH_TOKEN_KEY on the server before connecting Microsoft.",
                             status_code=400)
    try:
        return Fernet(key)
    except ValueError as exc:
        raise ConnectorError("The Microsoft credential key must be a valid Fernet key.",
                             status_code=400) from exc


def seal(payload):
    return _cipher().encrypt(json.dumps(payload).encode()).decode()


def unseal(value):
    try:
        return json.loads(_cipher().decrypt(value.encode()))
    except (InvalidToken, ValueError) as exc:
        raise ConnectorError(RECONNECT, status_code=400) from exc


def _client(account):
    try:
        client_id = str(uuid.UUID(account.client_id))
        tenant = (account.tenant_id or "common").lower()
        if tenant not in {"common", "organizations", "consumers"}:
            tenant = str(uuid.UUID(tenant))
    except (ValueError, AttributeError) as exc:
        raise ConnectorError("Enter the Entra application ID and a valid tenant in the connection settings.",
                             status_code=400) from exc
    return f"https://login.microsoftonline.com/{tenant}", client_id


def encrypt_client_secret(*, client_secret: str, tenant_id: str, client_id: str, mailbox: str) -> str:
    try:
        uuid.UUID(tenant_id)
        uuid.UUID(client_id)
    except (ValueError, AttributeError) as exc:
        raise ConnectorError("Enter the Entra directory (tenant) ID and application (client) ID.") from exc
    try:
        validate_email(mailbox)
    except ValidationError as exc:
        raise ConnectorError("Enter the exact mailbox email address for this application connection.") from exc
    return seal({"client_secret": client_secret})


def _application(account, cache):
    authority, client_id = _client(account)
    options = dict(authority=authority, token_cache=cache, instance_discovery=False, timeout=20)
    if account.graph_client_secret:
        secret = unseal(account.graph_client_secret)["client_secret"]
        return msal.ConfidentialClientApplication(client_id, client_credential=secret, **options)
    return msal.PublicClientApplication(client_id, **options)


def _scopes(account):
    return ["Mail.Read.Shared" if account.shared_mailbox else "Mail.Read", "User.Read"]


def _sdk_call(action):
    try:
        return action()
    except RequestException as exc:
        raise ConnectorError("Microsoft sign-in is temporarily unavailable.", status_code=424) from exc
    except ValueError as exc:
        raise ConnectorError("Microsoft could not resolve this sign-in. Check the Entra settings.", status_code=400) from exc


def _verify_identity(account, token):
    from .graph import _graph_get_json, GRAPH_BASE

    details = _graph_get_json(f"{GRAPH_BASE}/me?$select=id,userPrincipalName,mail", token)
    identity = details.get("id")
    if not identity or (account.graph_identity and account.graph_identity != identity):
        raise ConnectorError("Sign in with the original Microsoft account, or create a new connection.")
    account.graph_identity = identity
    account.username = details.get("mail") or details.get("userPrincipalName") or account.username


def begin(account):
    _cipher()
    payload = _sdk_call(lambda: _application(account, msal.SerializableTokenCache()).initiate_device_flow(
        scopes=_scopes(account),
    ))
    if not payload.get("device_code"):
        raise ConnectorError("Microsoft sign-in could not start. Check the Entra app settings.", status_code=400)
    interval = payload.get("interval", 5)
    flow = seal({
        "account_id": account.pk, "client_id": account.client_id, "tenant_id": account.tenant_id,
        "mailbox": account.shared_mailbox, "device_flow": payload,
        "next_poll": time.time() + interval,
    })
    return flow, {
        "user_code": payload["user_code"],
        "verification_uri": "https://microsoft.com/devicelogin",
        "interval": interval,
    }


def finish(account, flow):
    state = unseal(flow)
    device_flow = state.get("device_flow", {})
    if (
        device_flow.get("expires_at", 0) <= time.time() or state["account_id"] != account.pk
        or state["tenant_id"] != account.tenant_id or state["client_id"] != account.client_id
        or state["mailbox"] != account.shared_mailbox
    ):
        raise ConnectorError("Start Microsoft sign-in again.", status_code=400)
    if state["next_poll"] > time.time():
        return flow, False
    cache = msal.SerializableTokenCache()
    # Let MSAL make one attempt. The browser polls the web endpoint without tying up a worker.
    payload = _sdk_call(lambda: _application(account, cache).acquire_token_by_device_flow(
        device_flow, exit_condition=lambda _: True,
    ))
    error = payload.get("error")
    if error in {"authorization_pending", "slow_down"}:
        state["next_poll"] = time.time() + device_flow.get("interval", 5)
        return seal(state), False
    if not payload.get("access_token"):
        raise ConnectorError("Microsoft sign-in did not complete. Start sign-in again.", status_code=400)
    _verify_identity(account, payload["access_token"])
    _save_tokens(account, payload, cache)
    return "", True


def _save_tokens(account, payload, cache):
    account.graph_tokens = seal({
        "access": payload["access_token"],
        "msal_cache": cache.serialize(),
        "expires": time.time() + int(payload["expires_in"]),
    })
    account.save(update_fields=["graph_tokens", "graph_identity", "username"])


def _renew_tokens(account, current):
    cache = msal.SerializableTokenCache()
    cache.deserialize(current.get("msal_cache"))
    application = _sdk_call(lambda: _application(account, cache))
    if account.graph_client_secret:
        if not account.shared_mailbox:
            raise ConnectorError("Configure a mailbox address for this Microsoft application connection.")
        payload = _sdk_call(lambda: application.acquire_token_for_client(scopes=["https://graph.microsoft.com/.default"]))
        if not payload.get("access_token"):
            raise ConnectorError("Microsoft rejected the application credentials. Check the tenant ID, "
                                 "application ID and client secret value.", status_code=400)
    else:
        if current.get("refresh"):
            # MSAL's documented migration method preserves existing delegated connections.
            payload = _sdk_call(lambda: application.acquire_token_by_refresh_token(current["refresh"], _scopes(account)))
        else:
            identities = _sdk_call(application.get_accounts)
            payload = _sdk_call(lambda: application.acquire_token_silent(_scopes(account), identities[0])) if len(identities) == 1 else None
        payload = payload or {}
        if not payload.get("access_token"):
            raise ConnectorError(RECONNECT, status_code=400)
        if current.get("refresh"):
            _verify_identity(account, payload["access_token"])
    _save_tokens(account, payload, cache)
    return payload["access_token"]


def access_token(account):
    if not account.graph_tokens and not account.graph_client_secret:
        if not account.secret_env_var:
            raise ConnectorError(RECONNECT, status_code=400)
        return resolve_secret(account)
    current = unseal(account.graph_tokens) if account.graph_tokens else {}
    if current.get("expires", 0) > time.time() + 60:
        return current["access"]

    with transaction.atomic():
        saved = type(account).objects.select_for_update().get(pk=account.pk)
        current = unseal(saved.graph_tokens) if saved.graph_tokens else {}
        token = current["access"] if current.get("expires", 0) > time.time() + 60 else _renew_tokens(saved, current)
        account.graph_tokens = saved.graph_tokens
        return token
