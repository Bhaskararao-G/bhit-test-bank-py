"""Private local or S3 storage. Keys are generated server-side and never returned."""
from contextlib import contextmanager
from functools import lru_cache
from io import BytesIO
import logging
import os
from pathlib import Path
from uuid import uuid4

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import HTTPException, Response, UploadFile
from PIL import Image

from app.config import settings

MAX_BYTES = 5 * 1024 * 1024
log = logging.getLogger(__name__)


def read_upload(file: UploadFile, *, logo=False, image_only=False):
    raw = file.file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "Maximum upload size is 5 MiB")
    if not (logo or image_only) and file.content_type == "application/pdf":
        if raw.startswith(b"%PDF-") and b"%%EOF" in raw[-1024:]:
            return raw, "application/pdf"
        raise HTTPException(422, "Invalid PDF")
    try:
        with Image.open(BytesIO(raw), formats=["JPEG", "PNG"]) as image:
            mime = Image.MIME[image.format]
            if file.content_type != mime or image.width * image.height > 12_000_000:
                raise HTTPException(422, "Invalid image type or size")
            image.load()
            if logo or image_only:
                image.thumbnail((1024, 1024) if logo else (2048, 2048))
                clean = BytesIO()
                image.convert("RGBA").save(clean, format="PNG")
                if clean.tell() > MAX_BYTES:
                    raise HTTPException(413, "Converted PNG exceeds 5 MiB")
                return clean.getvalue(), "image/png"
            return raw, mime
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise HTTPException(422, "Expected a valid JPEG or PNG image") from None


@lru_cache
def client():
    return boto3.client("s3", endpoint_url=settings.partner_s3_endpoint)


@contextmanager
def storage():
    local = settings.partner_storage == "local"
    if (settings.partner_storage == "disabled" or (local and os.getenv("RENDER"))
            or (not local and not settings.partner_s3_bucket)):
        raise HTTPException(503, "Private partner storage is not configured")
    try:
        yield local
    except (OSError, BotoCoreError, ClientError):
        raise HTTPException(503, "Partner storage unavailable") from None


def store(data, mime):
    key = "partners/" + uuid4().hex
    with storage() as local:
        if local:
            path = Path(settings.partner_file_dir) / key
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            path.write_bytes(data)
        else:
            client().put_object(Bucket=settings.partner_s3_bucket, Key=key,
                                Body=data, ContentType=mime)
    return key


def discard(key):
    # Called after a committed deletion or a failed database write.
    try:
        with storage() as local:
            if local:
                (Path(settings.partner_file_dir) / key).unlink(missing_ok=True)
            else:
                client().delete_object(Bucket=settings.partner_s3_bucket, Key=key)
    except HTTPException:
        log.error("Partner storage cleanup required for orphaned object %s", key)


def download(doc):
    return file_response(doc.storage_key, doc.content_type, doc.document_type,
                         inline=doc.document_type == "logo")


def file_response(key, mime, name, *, inline=False):
    with storage() as local:
        if local:
            data = (Path(settings.partner_file_dir) / key).read_bytes()
        else:
            obj = client().get_object(Bucket=settings.partner_s3_bucket, Key=key)
            with obj["Body"] as stream:
                data = stream.read()
    ext = {"image/png": "png", "image/jpeg": "jpg", "application/pdf": "pdf"}[mime]
    disposition = "inline" if inline else "attachment"
    return Response(data, media_type=mime, headers={
        "Content-Disposition": f'{disposition}; filename="{name}.{ext}"',
        "X-Content-Type-Options": "nosniff",
    })
