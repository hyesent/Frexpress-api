"""Private Backblaze B2 object storage. Stores one encrypted object per attachment."""
from functools import lru_cache
import logging
from urllib.parse import urlsplit
from fastapi import HTTPException
from .config import settings

logger = logging.getLogger(__name__)


def _safe_diagnostic_context():
    """Return non-secret configuration facts useful for diagnosing B2 signing."""
    endpoint_host = None
    try:
        endpoint_host = urlsplit(settings.b2_endpoint_url or "").hostname
    except Exception:
        endpoint_host = "unparseable"
    return {
        "endpoint_host": endpoint_host or "missing",
        "region": settings.b2_region or "missing",
        "bucket_configured": bool(settings.b2_bucket),
        "key_id_configured": bool(settings.b2_application_key_id),
        "application_key_configured": bool(settings.b2_application_key),
    }


def _log_b2_exception(stage: str, exc: Exception):
    # Do not log exception text or traceback locals: SDK errors can contain
    # request URLs or other configuration details. The type + stack frames
    # identify the failing operation without exposing credentials.
    import traceback
    frames = "".join(traceback.format_tb(exc.__traceback__)) if exc.__traceback__ else ""
    logger.error(
        "Backblaze B2 diagnostic: stage=%s exception_type=%s context=%s\n%s",
        stage,
        type(exc).__name__,
        _safe_diagnostic_context(),
        frames,
    )


@lru_cache(maxsize=1)
def client():
    required=(settings.b2_application_key_id,settings.b2_application_key,settings.b2_bucket,settings.b2_endpoint_url)
    if not all(required):
        missing = [name for name, value in zip(
            ("B2_APPLICATION_KEY_ID", "B2_APPLICATION_KEY", "B2_BUCKET", "B2_ENDPOINT_URL"),
            required,
        ) if not value]
        logger.error("Backblaze B2 diagnostic: stage=configuration missing=%s context=%s", missing, _safe_diagnostic_context())
        raise HTTPException(503,"Backblaze B2 is not configured on the backend")
    try:
        import boto3
        from botocore.config import Config
        return boto3.client(
            "s3",
            endpoint_url=settings.b2_endpoint_url.rstrip("/"),
            aws_access_key_id=settings.b2_application_key_id,
            aws_secret_access_key=settings.b2_application_key,
            region_name=settings.b2_region,
            # Use path-style addressing for the backend-to-B2 object API.
            config=Config(signature_version="s3v4", s3={"addressing_style":"path"}, connect_timeout=10, read_timeout=180, retries={"max_attempts":5,"mode":"standard"}),
        )
    except Exception as exc:
        _log_b2_exception("client_initialization", exc)
        raise HTTPException(503,"Backblaze B2 client could not be initialized") from exc

def head(key:str):
    try:
        return client().head_object(Bucket=settings.b2_bucket,Key=key)
    except Exception as exc:
        _log_b2_exception("object_head", exc)
        raise HTTPException(502,"Backblaze could not verify the stored media object") from exc

def delete(key:str, version_id:str|None=None):
    if not key:
        return True
    try:
        params={"Bucket":settings.b2_bucket,"Key":key}
        if version_id:
            # B2 requires VersionId for permanent deletion; without it S3 DeleteObject
            # creates a hide marker and leaves the underlying bytes in older versions.
            params["VersionId"]=version_id
        client().delete_object(**params)
        return True
    except Exception as exc:
        response=getattr(exc,"response",{}) or {}
        code=str((response.get("Error") or {}).get("Code") or "")
        if code in {"NoSuchVersion","NoSuchKey","404"}:
            return True
        _log_b2_exception("object_delete", exc)
        return False

def upload_fileobj(key: str, fileobj, content_length: int):
    """Upload one encrypted object with PutObject first and managed transfer as fallback."""
    content_length = int(content_length)
    extra_args = {"ContentType": "application/octet-stream"}

    def verify_uploaded_object():
        meta = head(key)
        if int(meta.get("ContentLength", -1)) != content_length:
            error = HTTPException(502, "Backblaze stored an incomplete media object")
            error.b2_version_id = meta.get("VersionId")
            raise error
        if not meta.get("VersionId"):
            error = HTTPException(
                502,
                "Backblaze did not return an object version ID; permanent media deletion cannot be guaranteed",
            )
            error.b2_version_id = None
            raise error
        return meta

    b2 = client()

    # Prefer the simple, single-request S3 operation for normal attachment uploads.
    try:
        fileobj.seek(0)
        b2.put_object(
            Bucket=settings.b2_bucket,
            Key=key,
            Body=fileobj,
            ContentLength=content_length,
            ContentType=extra_args["ContentType"],
        )
    except Exception as put_exc:
        _log_b2_exception("object_upload_put_object", put_exc)

        # PutObject may have consumed the stream before the connection failed.
        # Rewind the same encrypted bytes before handing them to the managed transfer.
        try:
            fileobj.seek(0)
            from boto3.s3.transfer import TransferConfig
            config = TransferConfig(
                multipart_threshold=64 * 1024 * 1024,
                multipart_chunksize=16 * 1024 * 1024,
                max_concurrency=2,
                use_threads=True,
            )
            b2.upload_fileobj(
                fileobj,
                settings.b2_bucket,
                key,
                ExtraArgs=extra_args,
                Config=config,
            )
        except Exception as fallback_exc:
            _log_b2_exception("object_upload_upload_fileobj_fallback", fallback_exc)
            raise HTTPException(
                502,
                "The encrypted media file could not be stored in Backblaze",
            ) from fallback_exc

    # Verify size and version before the caller marks the transfer as ready.
    try:
        return verify_uploaded_object()
    except HTTPException:
        raise
    except Exception as exc:
        _log_b2_exception("object_upload_verification", exc)
        raise HTTPException(
            502,
            "Backblaze could not verify the stored media object",
        ) from exc


def get_stream(key: str):
    """Return a streaming B2 response body and its metadata without buffering it."""
    try:
        response = client().get_object(Bucket=settings.b2_bucket, Key=key)
        return response["Body"], int(response.get("ContentLength", 0))
    except Exception as exc:
        response=getattr(exc,"response",{}) or {}
        code=str((response.get("Error") or {}).get("Code") or "")
        _log_b2_exception("object_download", exc)
        if code in {"NoSuchKey","NoSuchVersion","404"}:
            raise HTTPException(404,"This media is no longer available. Ask the sender to send the file again.") from exc
        raise HTTPException(502,"Backblaze could not serve this media right now. Please try again.") from exc
