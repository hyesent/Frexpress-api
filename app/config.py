from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    supabase_url: str
    supabase_anon_key: str
    supabase_service_role_key: str = ""
    supabase_jwt_secret: str = ""
    allowed_origins: str = "http://localhost:3000,http://localhost:5173"
    max_message_bytes: int = 2_000_000
    dedupe_ttl_seconds: int = 600
    public_figure_ai_api_key: str = ""
    public_figure_ai_model: str = "gemini-2.5-flash"
    public_figure_search_api_key: str = ""
    public_figure_search_engine_id: str = ""
    public_figure_liveness_api_url: str = ""
    public_figure_liveness_api_key: str = ""
    verification_review_token: str = ""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def origins(self) -> list[str]:
        return [item.strip() for item in self.allowed_origins.split(",") if item.strip()]

    # Backblaze B2 S3-compatible object storage. Credentials stay on the backend.
    b2_application_key_id: str = ""
    b2_application_key: str = ""
    b2_bucket: str = ""
    b2_endpoint_url: str = ""
    b2_region: str = "eu-central-003"
    b2_url_ttl_seconds: int = 300

settings = Settings()
