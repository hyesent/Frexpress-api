"""Private Backblaze B2 access through its S3-compatible API. Stores ciphertext chunks only."""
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
            # Use path-style URLs for browser-facing presigned PUTs. This keeps the
            # signed host equal to the regional B2 endpoint and puts the bucket
            # in the canonical URI, avoiding virtual-host bucket routing issues.
            config=Config(signature_version="s3v4", s3={"addressing_style":"path"}),
        )
    except Exception as exc:
        _log_b2_exception("client_initialization", exc)
        raise HTTPException(503,"Backblaze B2 client could not be initialized") from exc

def _ttl():
    return max(60,min(900,settings.b2_url_ttl_seconds))

def presign_put(key:str):
    """Presign a binary PUT without binding Content-Type into SigV4.

    Browser uploads use Uint8Array ciphertext. Leaving Content-Type unsigned
    avoids requiring the browser to reproduce the exact header value used
    when the URL was generated.
    """
    try:
        return client().generate_presigned_url("put_object",Params={"Bucket":settings.b2_bucket,"Key":key},ExpiresIn=_ttl())
    except Exception as exc:
        _log_b2_exception("presigned_put_url_generation", exc)
        raise HTTPException(503,"Could not authorize a Backblaze B2 upload") from exc

def head(key:str):
    try:
        return client().head_object(Bucket=settings.b2_bucket,Key=key)
    except Exception as exc:
        raise HTTPException(409,"An encrypted media chunk is missing or incomplete") from exc

def delete(key:str):
    try:
        client().delete_object(Bucket=settings.b2_bucket,Key=key)
    except Exception:
        # Cleanup is best-effort; lifecycle cleanup can retry later.
        pass

def get_bytes(key:str)->bytes:
    try:
        response=client().get_object(Bucket=settings.b2_bucket,Key=key)
        return response["Body"].read()
    except Exception as exc:
        raise HTTPException(404,"Encrypted media chunk is unavailable") from exc
