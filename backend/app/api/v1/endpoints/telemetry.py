import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Union
from fastapi import APIRouter, BackgroundTasks, status
import logging
from app.core.config import settings
from app.models.telemetry import TelemetryPayload, SUSPayload, SUSSubmissionRequest
from app.core.supabase import get_supabase_client

router = APIRouter()
logger = logging.getLogger("govassist-telemetry")
_file_lock = threading.Lock()


def _save_private_record(filename: str, data: dict) -> None:
    """
    Guarda el registro en un archivo JSON local dentro de PRIVATE_DATA_PATH
    con permisos estrictos de propietario (0700 carpeta / 0600 archivo).
    """
    try:
        private_dir = Path(getattr(settings, "PRIVATE_DATA_PATH", "backend/data/private"))
        private_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(private_dir, 0o700)
        except OSError:
            pass

        target_file = private_dir / filename
        entry = {
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            **data,
        }

        with _file_lock:
            records = []
            if target_file.exists():
                try:
                    loaded = json.loads(target_file.read_text(encoding="utf-8"))
                    if isinstance(loaded, list):
                        records = loaded
                except Exception:
                    records = []
            records.append(entry)
            target_file.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")
            try:
                os.chmod(target_file, 0o600)
            except OSError:
                pass
        logger.info(f"Registro privado guardado exitosamente en {target_file}")
    except Exception as e:
        logger.error(f"Error guardando registro privado en {filename}: {e}")


def _compute_sus_score(scores: list[int]) -> float:
    """Calcula el puntaje oficial SUS (Brooke, 1996) en escala 0-100."""
    total = 0
    for idx, val in enumerate(scores):
        if idx % 2 == 0:  # reactivos impares (1, 3, 5, 7, 9 -> índice par)
            total += val - 1
        else:  # reactivos pares (2, 4, 6, 8, 10 -> índice impar)
            total += 5 - val
    return round(total * 2.5, 2)


def _save_to_supabase(table: str, data: dict):
    """Función de contingencia para escritura asíncrona segura."""
    try:
        client = get_supabase_client()
        if client:
            client.table(table).insert(data).execute()
            logger.info(f"Telemetría registrada en {table} exitosamente.")
        else:
            logger.warning(f"Modo offline activo. Métrica {table} guardada en bitácora local: {data}")
    except Exception as e:
        logger.error(f"Fallo al registrar telemetría en {table}: {str(e)}. Fallback a log local: {data}")


@router.post("/metrics", status_code=status.HTTP_201_CREATED, summary="Registra métricas cuantitativas T, E, L, S")
async def record_metrics(payload: TelemetryPayload, background_tasks: BackgroundTasks):
    """Captura métricas de rendimiento para la evaluación cuasi-experimental."""
    data = payload.model_dump()
    background_tasks.add_task(_save_private_record, "telemetry_metrics.json", data)
    background_tasks.add_task(_save_to_supabase, "telemetry_metrics", data)
    return {
        "status": "success",
        "record_type": "task_performance",
        "message": "Métricas T, E, L, S encoladas para registro.",
    }


@router.post("/sus", status_code=status.HTTP_201_CREATED, summary="Registra evaluación de usabilidad SUS")
async def record_sus(payload: Union[SUSPayload, SUSSubmissionRequest], background_tasks: BackgroundTasks):
    """Captura los 10 reactivos del cuestionario SUS y su puntaje global."""
    if isinstance(payload, SUSSubmissionRequest):
        scores = [
            payload.q1, payload.q2, payload.q3, payload.q4, payload.q5,
            payload.q6, payload.q7, payload.q8, payload.q9, payload.q10,
        ]
        sus_score = _compute_sus_score(scores)
        record = {
            "session_id": payload.session_id,
            "is_pre_test": payload.is_pre_test,
            "scores": scores,
            "global_score": sus_score,
        }
    else:
        sus_score = payload.global_score if payload.global_score is not None else _compute_sus_score(payload.scores)
        record = {
            "session_id": payload.session_id,
            "scores": payload.scores,
            "global_score": sus_score,
        }

    background_tasks.add_task(_save_private_record, "sus_evaluations.json", record)
    background_tasks.add_task(_save_to_supabase, "sus_evaluations", record)
    return {
        "status": "success",
        "sus_score": sus_score,
        "message": "Evaluación SUS encolada para registro.",
    }
