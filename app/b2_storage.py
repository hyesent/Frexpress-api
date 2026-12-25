"""Private Backblaze B2 access through its S3-compatible API. Stores ciphertext chunks only."""
from functools import lru_cache
from fastapi import HTTPException
from .config import settings

@lru_cache(maxsize=1)
def client():
    required=(settings.b2_application_key_id,settings.b2_application_key,settings.b2_bucket,settings.b2_endpoint_url)
    if not all(required):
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
            config=Config(signature_version="s3v4", s3={"addressing_style":"virtual"}),
        )
    except Exception as exc:
        raise HTTPException(503,"Backblaze B2 client could not be initialized") from exc

def _ttl():
    return max(60,min(900,settings.b2_url_ttl_seconds))

def presign_put(key:str,content_type:str):
    try:
        return client().generate_presigned_url("put_object",Params={"Bucket":settings.b2_bucket,"Key":key,"ContentType":content_type},ExpiresIn=_ttl())
    except Exception as exc:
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
