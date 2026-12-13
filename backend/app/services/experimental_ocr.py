"""
MÓDULO EXPERIMENTAL (VERSIÓN DE PRUEBA - AISLADO)
Extracción de datos desde fotografía tomada al momento (INE, CURP, Acta).
Procesamiento estrictamente en RAM (sin almacenamiento en disco) conforme a LGPDPPSO.
Puede eliminarse sin afectar el resto del sistema.
"""

import json
import logging
import os
import re
from typing import Any, Dict
from groq import Groq
from app.core.config import settings

logger = logging.getLogger("govassist-experimental-ocr")


def extract_document_data_from_image(image_base64: str, document_hint: str = "documento") -> Dict[str, Any]:
    """
    Analiza una imagen en Base64 en memoria volátil usando Groq Vision (si está configurado)
    y retorna los campos registrales extraídos.
    """
    api_key = (os.getenv("GROQ_API_KEY", "") or settings.GROQ_API_KEY).strip()
    if not image_base64 or len(image_base64) < 50:
        return {
            "success": False,
            "is_experimental": True,
            "message": "No se recibió una fotografía válida para analizar.",
            "extracted": {},
        }

    # Normalizar prefijo data URL si viene sin él
    data_url = image_base64 if image_base64.startswith("data:image") else f"data:image/jpeg;base64,{image_base64}"

    if not api_key or "invalid" in api_key.lower():
        return {
            "success": False,
            "is_experimental": True,
            "message": (
                "Versión de prueba: no hay GROQ_API_KEY configurada para ejecutar visión artificial sobre la foto. "
                "Puedes dictar o deletrear tus datos en el chat."
            ),
            "extracted": {},
        }

    prompt = (
        f"Eres un extractor OCR para trámites en México (documento presentado: {document_hint}). "
        "Puede ser cualquier documento oficial que contenga la CURP (INE, constancia CURP, acta de nacimiento, licencia, pasaporte, cartilla, etc.). "
        "Extrae con máxima precisión la clave CURP de 18 caracteres (4 letras, 6 dígitos, H/M/X, 5 letras, 1 alfanumérico, 1 dígito) "
        "y devuelve ÚNICAMENTE un JSON válido con las claves: "
        "'curp', 'nombres', 'primer_apellido', 'segundo_apellido', 'fecha_nacimiento', 'estado', 'genero'. "
        "Si un campo no es legible o no aparece, asigna null. No incluyas explicaciones fuera del JSON."
    )

    try:
        client = Groq(api_key=api_key)

        # Descubrir modelos de visión disponibles en la cuenta Groq del usuario
        preferred = [
            "meta-llama/llama-4-maverick-17b-128e-instruct",
            "meta-llama/llama-4-scout-17b-16e-instruct",
            "llama-3.2-90b-vision-preview",
            "llama-3.2-11b-vision-preview",
        ]
        available_ids: list[str] = []
        try:
            models_resp = client.models.list()
            all_ids = [m.id for m in getattr(models_resp, "data", [])]
            vision_ids = [
                mid for mid in all_ids
                if any(tag in mid.lower() for tag in ("vision", "llama-4", "scout", "maverick"))
            ]
            # Priorizar los preferidos que existan en la cuenta + cualquier otro modelo de visión
            available_ids = [m for m in preferred if m in vision_ids] + [m for m in vision_ids if m not in preferred]
        except Exception as list_err:
            logger.warning(f"[OCR Experimental] No se pudo listar modelos de Groq ({list_err}); usando lista por defecto.")
            available_ids = preferred

        if not available_ids:
            return {
                "success": False,
                "is_experimental": True,
                "message": (
                    "Tu cuenta de Groq no tiene actualmente modelos de visión habilitados. "
                    "Puedes dictar o deletrear tus datos directamente en el chat."
                ),
                "extracted": {},
            }

        last_err: Exception | None = None
        for model_id in available_ids:
            try:
                response = client.chat.completions.create(
                    model=model_id,
                    messages=[
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt},
                                {"type": "image_url", "image_url": {"url": data_url}},
                            ],
                        }
                    ],
                    temperature=0.0,
                )
                raw_content = (response.choices[0].message.content or "{}").strip()
                if raw_content.startswith("```"):
                    raw_content = raw_content.strip("`")
                    if raw_content.lower().startswith("json"):
                        raw_content = raw_content[4:].strip()
                extracted = json.loads(raw_content)
                if isinstance(extracted, dict) and extracted.get("curp"):
                    norm_curp = re.sub(r"[^A-Z0-9]", "", str(extracted["curp"]).upper())
                    m_curp = re.search(r"[A-Z]{4}\d{6}[HMX][A-Z]{5}[A-Z0-9]\d", norm_curp)
                    extracted["curp"] = m_curp.group(0) if m_curp else (norm_curp[:18] if len(norm_curp) >= 18 else extracted["curp"])
                return {
                    "success": True,
                    "is_experimental": True,
                    "message": f"Datos extraídos de la fotografía ({model_id}). Verifica que sean correctos antes de continuar.",
                    "extracted": extracted,
                }
            except Exception as model_err:
                last_err = model_err
                logger.warning(f"[OCR Experimental] Modelo {model_id} falló: {model_err}")
                continue

        raise RuntimeError(str(last_err) if last_err else "Ningún modelo de visión respondió.")
    except Exception as e:
        logger.error(f"[OCR Experimental] Error analizando imagen: {e}")
        return {
            "success": False,
            "is_experimental": True,
            "message": f"No se pudo procesar la fotografía en esta versión de prueba: {str(e)}",
            "extracted": {},
        }
