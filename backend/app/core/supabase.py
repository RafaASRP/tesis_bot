import logging
from typing import Any, Optional
from app.core.config import settings

logger = logging.getLogger("app.core.supabase")

class MockTable:
    def __init__(self, table_name: str) -> None:
        self.table_name = table_name

    def insert(self, data: Any) -> "MockTable":
        logger.info(f"[Offline Supabase Mock] Inserción en '{self.table_name}': {data}")
        return self

    def select(self, *args: Any, **kwargs: Any) -> "MockTable":
        return self

    def eq(self, *args: Any, **kwargs: Any) -> "MockTable":
        return self

    def order(self, *args: Any, **kwargs: Any) -> "MockTable":
        return self

    def limit(self, *args: Any, **kwargs: Any) -> "MockTable":
        return self

    def execute(self) -> dict[str, Any]:
        return {"data": [], "count": 0}

class MockSupabaseClient:
    def table(self, table_name: str) -> MockTable:
        return MockTable(table_name)

_client_instance: Optional[Any] = None

def get_supabase_client() -> Any:
    """
    Retorna la instancia singleton del cliente Supabase.
    Si las credenciales no son válidas o se trabaja de forma local/offline,
    retorna automáticamente un MockSupabaseClient para evitar caídas del backend.
    """
    global _client_instance
    if _client_instance is not None:
        return _client_instance

    url = getattr(settings, "SUPABASE_URL", "")
    key = getattr(settings, "SUPABASE_KEY", "")

    if (
        url 
        and key 
        and not any(mock_term in url.lower() for mock_term in ["mock", "invalid", "example"])
        and not any(mock_term in key.lower() for mock_term in ["mock", "invalid", "example"])
    ):
        try:
            from supabase import create_client
            _client_instance = create_client(url, key)
            logger.info("Cliente Supabase inicializado y conectado exitosamente.")
            return _client_instance
        except Exception as e:
            logger.error(f"Error al inicializar cliente Supabase: {str(e)}. Activando modo offline.")

    logger.warning("Supabase no configurado o en entorno offline. Operando con MockSupabaseClient.")
    _client_instance = MockSupabaseClient()
    return _client_instance

# Exportación directa para módulos que utilicen importación de atributo
supabase_client = get_supabase_client()
