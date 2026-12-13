# GovAssist Core (`v1.0.0`)

**DISEÑO E IMPLEMENTACIÓN DE UN BOT CONVERSACIONAL INTELIGENTE PARA LA GESTIÓN Y SIMPLIFICACIÓN DE TRÁMITES MEXICANOS DE IDENTIDAD Y SEGURIDAD SOCIAL**

---

## 1. Visión General

**GovAssist Core** es un asistente virtual conversacional y por voz diseñado para guiar y asistir a personas —con énfasis en adultos de mediana y avanzada edad y accesibilidad **WCAG 2.1 AA**— en la gestión de trámites federales en México mediante una arquitectura desacoplada **Frontend (Next.js 14) + Backend (FastAPI) + RPA (Playwright Human-in-the-Loop) + RAG (LlamaIndex/Pinecone)**:

1. **Interfaz Accesible por Voz y Texto (`frontend/`):** Next.js 14, React 18, TypeScript y Tailwind CSS con síntesis de voz modulada (`0.85x` vía Web Speech API), reconocimiento de voz automático tras cada instrucción, **Modo Deletreo** (letra por letra con soporte de mayúsculas/minúsculas), modo claro/oscuro y auditoría WCAG en desarrollo (`@axe-core/react`).
2. **Motor Conversacional FSM + NER + RAG (`backend/app/services/llm/groq_client.py`):** Máquina de estados efímera en RAM (`SESSION_STATES`), limpieza de muletillas conversacionales, normalización de deletreo y respaldo NER/síntesis con **Groq Cloud** (`llama3-8b-8192`) conectado al servicio RAG (`rag_service.py`).
3. **Automatización RPA con Human-in-the-Loop (`backend/app/services/rpa/`):** Playwright asíncrono sobre portales oficiales (`gob.mx/curp/`, `miregistrocivil.gob.mx`, `llave.gob.mx`, `serviciosdigitales.imss.gob.mx`, `citas.sre.gob.mx`, `cedulaprofesional.sep.gob.mx`) delegando únicamente la resolución de CAPTCHAs y pagos al usuario, con captura automática de PDFs oficiales.
4. **Privacidad por Diseño (LGPDPPSO) y Telemetría Académica (`backend/app/api/v1/endpoints/telemetry.py`):** Cero persistencia de datos personales, purga periódica de PDFs temporales (`cleaner.py`), cifrado Fernet (`security.py`) y registro de métricas cuantitativas (**T, E, L, S**) y cuestionario **SUS (Brooke, 1996)** en almacenamiento privado local (`0700`/`0600`) y Supabase.

```mermaid
flowchart LR
    U["Usuario (Voz / Texto)"] --> FE["Frontend Next.js 14 (TTS 0.85x + STT + Deletreo)"]
    FE -->|"REST /api/v1"| API["FastAPI + Uvicorn"]
    API --> FSM["Motor Conversacional (FSM + Limpieza + Groq NER)"]
    FSM --> RAG["RAGService (LlamaIndex + MiniLM + Pinecone/RAM)"]
    API --> RPA["Playwright RPA (HITL para CAPTCHA)"]
    RPA -->|"PDF Oficial"| FE
    FE -->|"T, E, L, S + SUS"| TEL["Telemetría (JSON Privado 0600 / Supabase)"]
```

---

## 2. Trámites Soportados

* **CURP** (consulta por datos personales con género Hombre, Mujer y No binario, o por clave alfanumérica de 18 caracteres).
* **Acta de Nacimiento** (flujo completo vía Cuenta Llave MX en `miregistrocivil.gob.mx`: login HITL, Aviso de Privacidad, extracción y verificación de datos en GovAssist, resumen de corrección de acta, selección de método de pago, Población/RFC y captura del comprobante PDF).
* **Creación de Cuenta Llave MX** (módulo interno integrado cuando el usuario no cuenta con Llave MX).
* **Semanas Cotizadas del IMSS** (con derivación automática al trámite de **Número de Seguridad Social** si el usuario no conoce su NSS).
* **Número de Seguridad Social (NSS)** (prellenado de CURP y confirmación de correo, captura de liga de verificación de correo para descarga de los 2 documentos oficiales).
* **Pasaporte SRE** (cálculo oficial de derechos de 3, 6 y 10 años con 50% de descuento INAPAM y acceso a citas).
* **Cédula Profesional SEP** (consulta en el Registro Nacional de Profesionistas).
* **Módulo Experimental (Aislado):** captura por fotografía de INE o documento (`experimental_ocr.py`) procesada exclusivamente en RAM.

---

## 3. Estructura del Repositorio

```text
tesis_bot/
├── backend/
│   ├── app/
│   │   ├── main.py                         # FastAPI, CORS, /health y lifespan (purga LGPDPPSO)
│   │   ├── core/
│   │   │   ├── config.py                   # Pydantic Settings v2
│   │   │   ├── cleaner.py                  # Purga periódica de PDFs cada 300 s
│   │   │   ├── security.py                 # Cifrado Fernet y enmascarado CURP/correo
│   │   │   └── supabase.py                 # Cliente Supabase con MockSupabaseClient offline
│   │   ├── models/                         # Contratos Pydantic v2 (chat.py, rpa.py, telemetry.py)
│   │   ├── api/v1/
│   │   │   ├── router.py                   # Montaje dinámico y resiliente de routers
│   │   │   └── endpoints/                  # chat.py, rpa.py, telemetry.py, experimental_ocr.py
│   │   └── services/
│   │       ├── llm/groq_client.py          # FSM, heurísticas de deletreo/muletillas y Groq NER
│   │       ├── rag/                        # ingestion.py y rag_service.py (LlamaIndex + MiniLM)
│   │       ├── rpa/                        # base.py, curp_bot.py, curp_clave_bot.py, acta_llave_bot.py, federal_bots.py
│   │       └── experimental_ocr.py         # Versión de prueba aislada (Groq Vision en RAM)
│   ├── data/
│   │   ├── raw_docs/                       # 5 fichas normativas oficiales (.md)
│   │   ├── downloads/                      # Almacén efímero de PDFs descargados
│   │   └── private/                        # Telemetría y SUS (permisos 0700/0600, ignorado en Git)
│   ├── tests/                              # test_api.py, test_rag_pipeline.py, test_resilience.py
│   ├── requirements.txt
│   └── run.py                              # Lanzador Uvicorn puerto 10000
├── frontend/
│   ├── src/
│   │   ├── app/                            # layout.tsx, page.tsx, globals.css
│   │   ├── components/                     # VoiceAssistantUI.tsx, ProcedureModal.tsx, FeedbackSUS.tsx, ExperimentalCameraOCR.tsx, AccessibilityAuditor.tsx
│   │   ├── hooks/                          # useSpeechRecognition.ts, useSpeechSynthesis.ts
│   │   └── lib/api.ts                      # Cliente HTTP tipado + cálculo SUS
│   └── package.json
├── Documentos_tecnicos/                    # Documentación técnica formal para la tesis
├── Dockerfile                              # Contenedor Python 3.11.9-slim + Chromium Playwright
├── pytest.ini
└── run.py                                  # Lanzador piloto en red local (puerto 8000)
```

---

## 4. Ejecución Local Rápida

### Backend (Terminal 1)
```bash
cd /Users/rafaelanchez/tesis_bot
conda activate TU_ENTORNO   # o source .venv/bin/activate
export GROQ_API_KEY="tu_api_key_de_groq"
PYTHONPATH=backend python backend/run.py
```

### Frontend (Terminal 2)
```bash
cd /Users/rafaelanchez/tesis_bot/frontend
npm install
npm run dev
```

* **Aplicación Web:** `http://localhost:3000`
* **Documentación Swagger:** `http://127.0.0.1:10000/docs`
* **Verificación de salud:** `http://127.0.0.1:10000/health`

---

## 5. Pruebas y Documentación Técnica

* Suite de pruebas: `pytest -v` (ver `backend/tests/`).
* Documentación técnica detallada en [`Documentos_tecnicos/`](Documentos_tecnicos/):
  * [`Especificacion_govassist_core.md`](Documentos_tecnicos/Especificacion_govassist_core.md)
  * [`GUIA_DESPLIEGUE_PRODUCCION.md`](Documentos_tecnicos/GUIA_DESPLIEGUE_PRODUCCION.md)
  * [`Nombre_proyecto_govassist-core.md`](Documentos_tecnicos/Nombre_proyecto_govassist-core.md)
