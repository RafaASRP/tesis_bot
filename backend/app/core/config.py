from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    PROJECT_NAME: str = "GovAssist Core API"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"
    SUPABASE_URL: str = ""
    SUPABASE_KEY: str = ""
    GROQ_API_KEY: str = ""
    PINECONE_API_KEY: str = ""
    PINECONE_INDEX_NAME: str = "govassist-docs"
    PINECONE_ENVIRONMENT: str = "us-east-1"
    SECRET_ENCRYPTION_KEY: str = ""
    DOWNLOADS_PATH: str = "backend/data/downloads"
    PRIVATE_DATA_PATH: str = "backend/data/private"
    RAW_DOCS_PATH: str = "backend/data/raw_docs"

    class Config:
        env_file = ".env"
        extra = "ignore"

settings = Settings()
