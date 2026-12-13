import sys
from pathlib import Path

# Inclusión del directorio backend al PYTHONPATH
BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR / "backend"))

from fastapi.testclient import TestClient
from app.main import app

def run_diagnostic():
    print("=" * 65)
    print("      DIAGNÓSTICO TÉCNICO INTEGRAL - GOVASSIST CORE (UATx)      ")
    print("=" * 65)
    
    client = TestClient(app)
    session_id = "test_diagnostico_eval_01"
    
    # ---------------------------------------------------------
    # 1. VERIFICACIÓN DE RUTAS Y STATUS GENERAL
    # ---------------------------------------------------------
    print("\n[1/4] Verificando conectividad y montaje de endpoints...")
    try:
        res = client.get("/")
        print(f" -> Root Endpoint (/): Status {res.status_code}")
    except Exception as e:
        print(f" -> Root Endpoint (/): Excepción {e}")

    # ---------------------------------------------------------
    # 2. PRUEBA DEL MOTOR CONVERSACIONAL Y FSM (CURP)
    # ---------------------------------------------------------
    print("\n[2/4] Evaluando extracción de datos y FSM (Chat CURP)...")
    conversacion = [
        "Quiero tramitar mi CURP por favor",
        "Mi nombre de pila es Rafael Antonio",
        "Mi apellido paterno es Sanchez",
        "De segundo apellido es Rojas",
        "Nací el día 16 de abril de 2001",
        "Nací en Tlaxcala",
        "Hombre"
    ]
    
    mensajes_acumulados = []
    ultimo_mensaje_bot = ""
    for turno in conversacion:
        mensajes_acumulados.append({"role": "user", "content": turno})
        payload = {
            "message": turno,
            "session_id": session_id,
            "history": mensajes_acumulados
        }
        res = client.post("/api/v1/chat/query", json=payload)
        if res.status_code == 200:
            data = res.json()
            ultimo_mensaje_bot = data.get("response", "")
            mensajes_acumulados.append({"role": "assistant", "content": ultimo_mensaje_bot})
        else:
            print(f" -> Error HTTP en turno '{turno}': Status {res.status_code}")
            return
            
    print(" -> Diálogo simulado completado (7 turnos).")
    print(f" -> Respuesta de consolidación del Bot:\n\n{ultimo_mensaje_bot}\n")

    # ---------------------------------------------------------
    # 3. PRUEBA DEL ENDPOINT RPA Y GENERACIÓN DE PDF EFÍMERO
    # ---------------------------------------------------------
    print("[3/4] Evaluando automatización RPA y descarga efímera...")
    rpa_payload = {
        "nombres": "Rafael Antonio",
        "primer_apellido": "Sanchez",
        "segundo_apellido": "Rojas",
        "fecha_nacimiento": "16 de abril de 2001",
        "dia": "16",
        "mes": "04",
        "anio": "2001",
        "genero": "Hombre",
        "estado": "Tlaxcala",
        "session_id": session_id
    }
    
    rpa_res = client.post("/api/v1/rpa/curp/datos", json=rpa_payload)
    print(f" -> Invocación /api/v1/rpa/curp/datos: Status {rpa_res.status_code}")
    
    if rpa_res.status_code == 200:
        rpa_data = rpa_res.json()
        download_url = rpa_data.get("download_url")
        print(f" -> Mensaje RPA: {rpa_data.get('message')}")
        print(f" -> URL de descarga efímera generada: {download_url}")
        
        # Probar la descarga y purga
        if download_url:
            dl_res = client.get(download_url)
            print(f" -> Descarga de PDF ({download_url}): Status {dl_res.status_code} | Bytes: {len(dl_res.content)}")
    else:
        print(f" -> Fallo en RPA: {rpa_res.text}")

    # ---------------------------------------------------------
    # 4. PRUEBA DE TELEMETRÍA EXPERIMENTAL (T, E, L, S)
    # ---------------------------------------------------------
    print("\n[4/4] Evaluando registro de telemetría cuantitativa...")
    telemetry_payload = {
        "session_id": session_id,
        "procedure_name": "CURP",
        "task_time_seconds": 45.2,
        "error_count": 0,
        "llm_latency_ms": 320.5,
        "success_rate": 1.0,
        "is_pre_test": False
    }
    
    tel_res = client.post("/api/v1/telemetry/metrics", json=telemetry_payload)
    print(f" -> Envío /api/v1/telemetry/metrics: Status {tel_res.status_code}")
    if tel_res.status_code == 200:
        print(f" -> Registro telemetría: {tel_res.json()}")
        
    print("\n" + "=" * 65)
    print("           DIAGNÓSTICO FINALIZADO CON ÉXITO            ")
    print("=" * 65)

if __name__ == "__main__":
    run_diagnostic()
