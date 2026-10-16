import logging
import boto3
from botocore.config import Config
from app.config import settings

logger = logging.getLogger(__name__)

class StorageService:
    def __init__(self):
        self.access_key = settings.R2_ACCESS_KEY_ID
        self.secret_key = settings.R2_SECRET_ACCESS_KEY
        self.endpoint_url = settings.R2_ENDPOINT_URL
        self.bucket_name = settings.R2_BUCKET_NAME
        
        self.initialized = False
        
        # Check if R2 configuration is present and is not a placeholder
        has_keys = bool(self.access_key and self.secret_key and self.endpoint_url)
        is_placeholder = "your_cloudflare_account_id" in (self.endpoint_url or "")
        
        if has_keys and not is_placeholder:
            try:
                # Cloudflare R2 requires standard signature version s3v4 and region_name='auto'
                self.s3_client = boto3.client(
                    's3',
                    endpoint_url=self.endpoint_url,
                    aws_access_key_id=self.access_key,
                    aws_secret_access_key=self.secret_key,
                    region_name='auto',
                    config=Config(signature_version='s3v4')
                )
                self.initialized = True
                logger.info("Cloudflare R2 client initialized successfully.")
            except Exception as e:
                logger.error(f"Failed to initialize S3 client: {e}")
        else:
            if is_placeholder:
                logger.warning("Cloudflare R2 endpoint is using placeholder 'your_cloudflare_account_id'. Operating in local fallback mock mode.")
            else:
                logger.warning("Cloudflare R2 keys not configured. Operating in local fallback mock mode.")

    def generate_presigned_upload_url(self, file_key: str, file_type: str, expires_in: int = 900) -> str:
        """
        Generates a pre-signed URL for direct upload to R2/S3.
        Default expiration: 15 minutes.
        """
        if not self.initialized:
            raise RuntimeError("R2 storage is not configured")

        try:
            url = self.s3_client.generate_presigned_url(
                ClientMethod='put_object',
                Params={
                    'Bucket': self.bucket_name,
                    'Key': file_key,
                    'ContentType': file_type
                },
                ExpiresIn=expires_in
            )
            return url
        except Exception as e:
            logger.error(f"Failed to generate pre-signed upload URL: {e}")
            raise RuntimeError("Could not create R2 upload URL") from e

    def upload_bytes(self, file_bytes: bytes, file_key: str, content_type: str = "image/jpeg") -> str:
        """
        Uploads raw bytes directly to Cloudflare R2 bucket.
        Returns the public/download URL or relative fallback URL.
        """
        if self.initialized:
            try:
                self.s3_client.put_object(
                    Bucket=self.bucket_name,
                    Key=file_key,
                    Body=file_bytes,
                    ContentType=content_type,
                )
                logger.info(f"✅ Uploaded {len(file_bytes)} bytes to Cloudflare R2 key: {file_key}")
                # If R2 public custom domain or presigned URL is desired
                if settings.R2_ENDPOINT_URL:
                    return f"{settings.R2_ENDPOINT_URL.rstrip('/')}/{self.bucket_name}/{file_key}"
            except Exception as e:
                logger.error(f"Failed to upload bytes to Cloudflare R2: {e}")
        return ""

    def generate_presigned_download_url(self, file_key: str, expires_in: int = 86400) -> str:
        """
        Generates a pre-signed URL for downloading/viewing a file.
        Default expiration: 24 hours.
        """
        if not self.initialized:
            raise RuntimeError("R2 storage is not configured")

        try:
            url = self.s3_client.generate_presigned_url(
                ClientMethod='get_object',
                Params={
                    'Bucket': self.bucket_name,
                    'Key': file_key
                },
                ExpiresIn=expires_in
            )
            return url
        except Exception as e:
            logger.error(f"Failed to generate pre-signed download URL: {e}")
            raise RuntimeError("Could not create R2 download URL") from e

    def object_exists(self, file_key: str) -> bool:
        if not self.initialized:
            return False
        try:
            self.s3_client.head_object(Bucket=self.bucket_name, Key=file_key)
            return True
        except Exception:
            return False

    def delete_object(self, file_key: str) -> bool:
        """Deletes an object from Cloudflare R2 bucket."""
        if not self.initialized:
            return False
        try:
            self.s3_client.delete_object(Bucket=self.bucket_name, Key=file_key)
            logger.info(f"🗑️ Deleted Cloudflare R2 key: {file_key}")
            return True
        except Exception as e:
            logger.error(f"Failed to delete object from Cloudflare R2: {e}")
            return False

storage_service = StorageService()
