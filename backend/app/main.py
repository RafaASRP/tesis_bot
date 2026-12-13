from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.v1.router import api_router
from app.core.config import settings
from app.core.cleaner import setup_cleanup_task


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_cleanup_task()
    yield


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    lifespan=lifespan,
)

# Configuración corregida de CORS para producción (Vercel -> Render)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,  # Requerido en False cuando allow_origins es ["*"] para evitar bloqueos del navegador
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix=settings.API_V1_STR)


@app.get("/")
async def root():
    return {"message": "GovAssist Core Backend is running", "status": "online"}


@app.get("/health")
async def health_check():
    return {"status": "ok", "message": "GovAssist Core Backend operando correctamente"}
