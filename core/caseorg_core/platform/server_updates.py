"""Session-authenticated bridge to the local deployment supervisor."""
import json
from pathlib import Path
import socket

from django.conf import settings
from rest_framework.decorators import api_view, parser_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.response import Response

from . import version
from .access import UPDATE_SERVER, can

CHUNK = 4 * 1024**2


def exchange(message, block=None):
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(20)
        connection.connect(str(Path(settings.BACKUP_DIR) / ".cortex-update.sock"))
        connection.sendall(json.dumps(message).encode() + b"\n")
        if block is not None:
            for part in block.chunks():
                connection.sendall(part)
        with connection.makefile("rb") as reply:
            return json.loads(reply.readline(8192))


@api_view(["GET", "POST"])
@parser_classes([JSONParser, MultiPartParser])
def server_update(request):
    if version.EDITION != "server" or not can(request.user, UPDATE_SERVER):
        raise PermissionDenied("Only the server owner can install updates.")
    message = {"actor": str(request.user.pk), "action": "status"}
    block = None
    if request.method == "POST":
        if int(request.META.get("CONTENT_LENGTH") or 0) > CHUNK + 8192:
            return Response({"detail": "Upload chunk too large."}, status=413)
        data = request.data
        action = data.get("action") if isinstance(data, dict) else None
        message["action"] = action
        if action == "begin":
            message["size"] = data.get("size")
        elif action == "chunk":
            block = request.FILES.get("file")
            offset = data.get("offset")
            if (not block or not 0 < block.size <= CHUNK or not isinstance(offset, str)
                    or not offset.isascii() or not offset.isdigit() or len(offset) > 12):
                return Response({"detail": "Invalid package chunk."}, status=400)
            message.update(offset=int(offset), length=block.size, token=data.get("token"))
        elif action == "install":
            message["package_id"] = data.get("package_id")
        else:
            return Response({"detail": "Unknown update request."}, status=400)
    try:
        if len(json.dumps(message)) > 1024:
            return Response({"detail": "Invalid update request."}, status=400)
        result = exchange(message, block)
    except (OSError, ValueError):
        return Response({"detail": "The update service is offline. Check the Docker installation."}, status=503)
    return Response(result, status=409 if "detail" in result else 200, headers={"Cache-Control": "no-store"})
