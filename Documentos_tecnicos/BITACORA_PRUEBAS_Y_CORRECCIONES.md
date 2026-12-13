# Bitácora de Pruebas en Vivo y Correcciones — GovAssist Core

**Fecha de registro:** 12 de diciembre de 2026  
**Alcance:** Ajustes funcionales, de accesibilidad (WCAG / adultos mayores), reconocimiento de voz (STT), privacidad (LGPDPPSO) y automatización RPA (Playwright HITL) detectados durante las pruebas de validación del sistema.

---

## 1. Ajustes de Alcance y Experiencia de Usuario (UX / Voz)

| # | Hallazgo / Problema detectado | Solución implementada | Archivos modificados |
| :--- | :--- | :--- | :--- |
| 1 | **Trámite fuera del perfil objetivo:** Cédula Profesional SEP no es prioritaria para la población objetivo. | Se deshabilitó momentáneamente en botones rápidos, saludos, catálogo/intenciones del motor conversacional y endpoint `/rpa/cedula` (de forma reversible). | `frontend/src/components/VoiceAssistantUI.tsx`, `frontend/src/components/ChatContainer.tsx`, `frontend/src/app/layout.tsx`, `backend/app/services/llm/groq_client.py`, `backend/app/api/v1/endpoints/rpa.py`, `backend/app/models/chat.py` |
| 2 | **Presentación inicial densa:** Un solo bloque largo dificultaba la comprensión auditiva. | Se dividió el inicio en 3 mensajes secuenciales con pausas (`450 ms`): presentación, aviso de micrófono automático y trámites disponibles. | `frontend/src/components/VoiceAssistantUI.tsx` |
| 3 | **Saludos repetidos al elegir trámite:** Repetía saludos extensos al iniciar cualquier trámite. | Se eliminaron los saludos redundantes al entrar a CURP, Acta, Llave MX, IMSS, NSS y Pasaporte para ir directo a las opciones o datos requeridos. | `backend/app/services/llm/groq_client.py` |
| 4 | **Texto de botón inicial fijo:** Decía *"Tocar la pantalla para Iniciar"* incluso en PC/laptop. | Detección de dispositivo (`pointer: coarse` / UA móvil) para mostrar *"Tocar la pantalla para Iniciar"* en móvil/tableta y *"Hacer clic para Iniciar"* en escritorio. | `frontend/src/components/VoiceAssistantUI.tsx` |

---

## 2. Reconocimiento de Voz (STT), Deletreo y Normalización

| # | Hallazgo / Problema detectado | Solución implementada | Archivos modificados |
| :--- | :--- | :--- | :--- |
| 5 | **Corte prematuro al deletrear (`"pa s"`):** El micrófono cortaba a los `2.8 s` sin activar el modo deletreo ni entender frases como *"te lo voy a deletrear eh a n"* o *"d de dedo"*. | Se activó automáticamente `isSpellingMode` cuando el bot pide deletrear (ampliando espera a `10 s` + botón *"Enviar lo dictado ahora"*), y se amplió `normalize_spelled_input` para limpiar introducciones, homófonos STT (`eh`, `ah`, `oh`, `ve`), analogías (`"X de Y"`) y `"espacio"`. | `frontend/src/components/VoiceAssistantUI.tsx`, `backend/app/services/llm/groq_client.py` |
| 6 | **Acentos en nombres y apellidos:** Los portales oficiales rechazan tildes en campos registrales. | Se agregó `_strip_accents_keep_enie` en `clean_given_names`, `clean_paterno` y `clean_materno` para quitar tildes/diéresis conservando la `Ñ`/`ñ`. | `backend/app/services/llm/groq_client.py` |
| 7 | **Errores STT en trámites y bloqueo con RAG (`"quiero mi cuerpo"`):** Transcribía *"CURP"* como *"cuerpo"* y activaba RAG innecesariamente dejando la UI en *"Procesando en gob.mx..."*. | Se agregaron variantes fonéticas (`cuerpo`, `cur`, `corp`, `curt`, `ims`, `inms`) en `detect_procedure_intent` y se restringió `_answer_with_rag` solo a preguntas informativas (`_is_normative_question`). | `backend/app/services/llm/groq_client.py` |
| 8 | **Palabras pegadas y fallos con `"en mayúscula"` (`"esrafasat130..."`, `"enmayúsculacoreja"`):** `useSpeechRecognition` concatenaba segmentos sin espacio y `smartFormatVoiceTranscript` pegaba `"enmayúscula"`. | Se unieron los segmentos con espacio (`parts.join(' ')`), se corrigió el manejo de `"(en) mayúscula"` y nombres de letras en ambos lados, y se agregó `preserve_case=True` para contraseñas. | `frontend/src/hooks/useSpeechRecognition.ts`, `frontend/src/components/VoiceAssistantUI.tsx`, `backend/app/services/llm/groq_client.py` |
| 9 | **Palabras cortas `"Sí"` / `"No"` ignoradas en turnos seguidos:** `lastProcessedRef.current` bloqueaba respuestas idénticas consecutivas y Chrome emitía hipótesis alternativas más precisas detrás de la primera. | Se reinicia `lastProcessedRef.current = ''` al volver a escuchar, se redujo la espera de confirmaciones cortas a `0.9 s`, se habilitó `recognition.maxAlternatives = 5` con `pickBestVoiceAlternative` (gasto 0) y se cubrió `"sí"`/`"no"` en todos los pasos de `ProcedureModal.tsx`. | `frontend/src/hooks/useSpeechRecognition.ts`, `frontend/src/components/VoiceAssistantUI.tsx`, `frontend/src/components/ProcedureModal.tsx`, `backend/app/services/llm/groq_client.py` |
| 10 | **Interferencia de la palabra `"listo"` en dictado de CURP/RFC:** Pedir *"di listo"* contaminaba el dictado y faltaba `llaveCurpConfirmStep` en el `useEffect` de voz. | Se eliminó la indicación de decir `"listo"`, se avanza por silencio tras detener la voz, se ajustó `normalizeSpelledRfc(..., 18)` para CURP y se agregaron los estados de confirmación al `useEffect` de locución. | `frontend/src/components/ProcedureModal.tsx` |

---

## 3. Privacidad (LGPDPPSO) y Reporte Real de Errores

| # | Hallazgo / Problema detectado | Solución implementada | Archivos modificados |
| :--- | :--- | :--- | :--- |
| 11 | **Persistencia de datos al recargar la página:** `window.sessionStorage` conservaba el mismo `session_id` tras `F5`/`Cmd+R`, mezclando datos de la sesión anterior. | Se eliminó el uso de `sessionStorage` para el `session_id` (solo en RAM) y se creó `POST /api/v1/chat/reset` invocado en `pagehide`/`beforeunload` para purgar `SESSION_STATES`. | `frontend/src/lib/api.ts`, `frontend/src/components/VoiceAssistantUI.tsx`, `backend/app/api/v1/endpoints/chat.py` |
| 12 | **Falso éxito cuando el RPA fallaba (`"¡CURP Listo!"`):** `/rpa/curp/datos` y `/rpa/curp/clave` devolvían `success=True` con un PDF de contingencia ante excepciones. | Se eliminó el falso `success=True`; ahora devuelven `success=False` con el error real y `ProcedureModal` notifica al asistente vía `onProcedureError`. | `backend/app/api/v1/endpoints/rpa.py`, `frontend/src/components/ProcedureModal.tsx`, `frontend/src/components/VoiceAssistantUI.tsx` |
| 13 | **Bloqueo de 180 s en error de login Llave MX:** La ventana quedaba minimizada 3 minutos sin detectar `"Inicio de sesión incorrecto"`. | Se agregó detección inmediata de alertas de error en `login_and_open_acta`, cerrando el navegador y reportando el mensaje al usuario; además se añadió confirmación previa de correo y contraseña en el chat. | `backend/app/services/rpa/acta_llave_bot.py`, `backend/app/api/v1/endpoints/rpa.py`, `backend/app/services/llm/groq_client.py` |

---

## 4. Automatización RPA (CURP, Acta de Nacimiento y Creación de Llave MX)

| # | Hallazgo / Problema detectado | Solución implementada | Archivos modificados |
| :--- | :--- | :--- | :--- |
| 14 | **Campos de fecha, sexo y estado rechazados por Ember.js en `gob.mx/curp/`:** El portal los marcaba como obligatorios al pulsar *Buscar*. | Se espera la hidratación de opciones en `#tab-02`, se escribe el año con `press_sequentially`, se seleccionan los `<select>` con `select_option` + `jQuery.trigger('change')` y se normalizan tildes en `STATE_NAMES`. | `backend/app/services/rpa/curp_bot.py` |
| 15 | **Falta de guías visuales previas para captchas y botones:** Los adultos mayores no identificaban qué ícono presionar antes de abrir el portal. | Se integraron guías visuales previas (`pre_guide`) con imágenes reales (`curp-captcha.png`, `curp-buscar.png`, `acta-hcaptcha.png`, `acta-recaptcha.png`, `acta-siguiente.png`), locución a `0.85x` y cuenta regresiva de `8 s` con opción de pausa. | `frontend/public/guides/*`, `frontend/src/components/ProcedureModal.tsx`, `frontend/src/components/VoiceAssistantUI.tsx` |
| 16 | **Ventana del gobierno sin dinamismo ni clic automático en Llave MX:** No enviaba `"Iniciar sesión"` (botón `disabled`), no minimizaba al volver a GovAssist o afectaba otras ventanas vía `osascript`. | Se espera a que `Iniciar sesión` quede habilitado, se usa exclusivamente CDP `Browser.setWindowBounds` sobre el `windowId` de la sesión y se alterna minimizar/restaurar entre etapas. | `backend/app/services/rpa/acta_llave_bot.py` |
| 17 | **Verificación de datos del acta y captura de pago:** Faltaba auto-scroll al leer datos, captura separada y corrección puntual. | Se implementó lectura secuencial con `scrollIntoView`, flujo paso a paso (`método` → `población` → `RFC` deletreado) y corrección aislada por campo (`editingPayField`). | `frontend/src/components/ProcedureModal.tsx` |
| 18 | **Cierre de pago en Ventanilla y Tarjeta (BSD Wallet/Afirme):** Faltaba soporte para ambos modales finales y la pasarela de tarjeta. | Se detecta `"Confirmar y generar formato de pago"` (descarga automática) y `"Confirmar y continuar al pago"` → botón verde `"Proceder al pago"` → captura efímera en RAM de tarjeta (`/rpa/acta/pago/tarjeta`) → captcha de letras y botón `"Pagar"`. | `backend/app/services/rpa/acta_llave_bot.py`, `backend/app/api/v1/endpoints/rpa.py`, `backend/app/models/rpa.py`, `frontend/src/components/ProcedureModal.tsx` |
| 19 | **Rama "No tengo cuenta Llave MX":** Faltaba el flujo guiado completo desde `"Crear cuenta"` (con manejo de nueva pestaña `RegistroCiudadano.xhtml`) hasta regresar al inicio de Acta. | Se implementaron los pasos `/rpa/llave-mx/iniciar`, `/rpa/llave-mx/curp` (con detección de error RENAPO y cambio a nueva pestaña), `/rpa/llave-mx/domicilio`, `/rpa/llave-mx/contacto` y `/rpa/llave-mx/password` (requisitos + clic automático en `"Crear cuenta"` + regreso automático al trámite de Acta). | `backend/app/services/rpa/acta_llave_bot.py`, `backend/app/api/v1/endpoints/rpa.py`, `backend/app/models/rpa.py`, `backend/app/services/llm/groq_client.py`, `frontend/src/components/ProcedureModal.tsx`, `frontend/src/components/VoiceAssistantUI.tsx` |

---

## 5. Estado de Verificación Técnica
* **Frontend (`npx tsc --noEmit`):** Pasa con `0` errores de tipos tras la última edición.
* **Backend (`python3 -m py_compile`):** Pasa sin errores de sintaxis en todos los módulos modificados (`models/rpa.py`, `models/chat.py`, `endpoints/chat.py`, `endpoints/rpa.py`, `groq_client.py`, `curp_bot.py`, `acta_llave_bot.py`).
* **Telemetría acumulada:** `60` registros cuantitativos en `backend/data/private/telemetry_metrics.json`.
* **Pendiente recomendado:** Actualizar `backend/tests/test_rag_pipeline.py` y `test_status.py` al contrato actual (`messages`/`reply` y `/telemetry/metrics`) y consolidar los cambios en commits de Git.
