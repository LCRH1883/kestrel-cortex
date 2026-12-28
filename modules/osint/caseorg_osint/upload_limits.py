from django.core.files.uploadhandler import FileUploadHandler, StopUpload
from rest_framework.exceptions import APIException, ValidationError

from .recordings import media_type

MAX_UPLOAD = 32 * 1024 * 1024
MAX_RECORDING = 1024 * 1024 * 1024


class UploadLimit(APIException):
    status_code = 413
    default_detail = "This file is too large. A recording may be up to 1 GiB and any other file up to 32 MiB."


def original_limit(filename):
    return MAX_RECORDING if media_type(filename) else MAX_UPLOAD


def single_upload(request, hint, *, recordings=False):
    files = request.FILES  # Parsing runs the streaming limit handler.
    if getattr(request, "osint_upload_too_large", False):
        raise UploadLimit()
    if set(files) != {"file"} or len(files.getlist("file")) != 1:
        raise ValidationError({"file": hint})
    upload = files["file"]
    if upload.size > (original_limit(upload.name) if recordings else MAX_UPLOAD):
        raise UploadLimit()
    return upload


class EvidenceUploadLimit(FileUploadHandler):
    """Count bytes before Django spools multipart files, including chunked requests."""

    def __init__(self, request=None):
        super().__init__(request)
        self.received = 0
        self.limit = MAX_UPLOAD

    def new_file(self, field_name, file_name, *args, **kwargs):
        super().new_file(field_name, file_name, *args, **kwargs)
        # The total stays bounded by the largest limit, however many files one request holds.
        self.limit = max(self.limit, original_limit(file_name or ""))

    def receive_data_chunk(self, raw_data, start):
        self.received += len(raw_data)
        if self.received > self.limit:
            self.request.osint_upload_too_large = True
            raise StopUpload(connection_reset=True)
        return raw_data

    def file_complete(self, file_size):
        return None
