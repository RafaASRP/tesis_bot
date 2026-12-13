from typing import Any, Dict, Optional
from fastapi import APIRouter
from pydantic import BaseModel, Field
from app.services.experimental_ocr import extract_document_data_from_image

router = APIRouter()


class ExperimentalOCRRequest(BaseModel):
    image_base64: str = Field(..., description="Fotografía en formato Base64 o Data URL")
    document_hint: str = Field(default="INE o documento oficial", description="Tipo de documento capturado")
    session_id: Optional[str] = Field(default="default_session")


class ExperimentalOCRResponse(BaseModel):
    success: bool
    is_experimental: bool = True
    message: str
    extracted: Dict[str, Any] = Field(default_factory=dict)


@router.post("/ocr/extract", response_model=ExperimentalOCRResponse, summary="[PRUEBA] Extrae datos desde fotografía")
async def experimental_extract_ocr(payload: ExperimentalOCRRequest) -> ExperimentalOCRResponse:
    result = extract_document_data_from_image(
        image_base64=payload.image_base64,
        document_hint=payload.document_hint,
    )
    return ExperimentalOCRResponse(**result)
