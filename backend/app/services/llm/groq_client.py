import os
import re
import json
import logging
import unicodedata
from typing import Any, Dict, List, Tuple, Optional
from pydantic import BaseModel, Field
from groq import Groq

logger = logging.getLogger("govassist-groq")

# Tipado estricto con Pydantic v2
class CurpSlots(BaseModel):
    nombres: Optional[str] = None
    primer_apellido: Optional[str] = None
    segundo_apellido: Optional[str] = None
    fecha: Optional[str] = None
    estado: Optional[str] = None
    genero: Optional[str] = None

class SessionState(BaseModel):
    status: str = "idle"  # idle | collecting | confirming | asking_correction_slot | correcting_slot | collecting_procedure | confirmed
    intent: Optional[str] = None
    greeted: bool = False
    last_prompted_slot: Optional[str] = None
    correcting_field: Optional[str] = None
    slots: CurpSlots = Field(default_factory=CurpSlots)
    procedure_data: Dict[str, Any] = Field(default_factory=dict)
    pending_followup_procedures: List[str] = Field(default_factory=list)
    return_to_procedure: Optional[str] = None


class _NLPEngineStub:
    """Referencia de compatibilidad para pruebas de resiliencia offline."""
    def __init__(self) -> None:
        self.client: Optional[Groq] = None


nlp_engine = _NLPEngineStub()

# Almacén efímero en RAM (LGPDPPSO - Zero Persistence)
SESSION_STATES: Dict[str, SessionState] = {}

# Vocabulario de control utilizado para no confundir la indicación de un error con un valor real
META_CORRECTION_WORDS = {
    "el", "la", "los", "las", "un", "una", "en", "de", "del", "mi", "mis",
    "error", "errores", "esta", "está", "estan", "están", "es", "son",
    "dato", "datos", "campo", "campos", "parte", "partes",
    "nombre", "nombres", "pila", "apellido", "apellidos", "primer", "segundo",
    "paterno", "materno", "fecha", "nacimiento", "estado", "entidad",
    "genero", "género", "sexo", "mal", "incorrecto", "incorrecta",
    "incorrectos", "incorrectas", "corregir", "cambiar", "por", "favor",
    "tengo", "tiene", "hubo", "hay", "seria", "sería", "fue"
}

# ==============================================================================
# MOTORES HEURÍSTICOS DE LIMPIEZA, DELETREO Y NORMALIZACIÓN LÉXICA
# ==============================================================================

SPANISH_LETTER_NAMES = {
    "a": "A", "ah": "A", "be": "B", "b": "B", "be grande": "B", "be alta": "B", "be larga": "B",
    "ce": "C", "c": "C", "de": "D", "d": "D",
    "e": "E", "eh": "E", "efe": "F", "f": "F", "ge": "G", "je": "G", "g": "G",
    "hache": "H", "ache": "H", "h": "H",
    "i": "I", "i latina": "I", "jota": "J", "j": "J",
    "ka": "K", "ca": "K", "k": "K",
    "ele": "L", "l": "L", "doble ele": "LL", "elle": "LL",
    "eme": "M", "m": "M", "ene": "N", "n": "N", "eñe": "Ñ", "ñ": "Ñ",
    "o": "O", "oh": "O", "pe": "P", "p": "P",
    "cu": "Q", "ku": "Q", "q": "Q",
    "erre": "R", "ere": "R", "r": "R", "doble erre": "RR", "doble ere": "RR",
    "ese": "S", "s": "S", "te": "T", "t": "T",
    "u": "U", "uh": "U", "uve": "V", "ve": "V", "v": "V", "be chica": "V", "ve chica": "V", "ve corta": "V",
    "doble uve": "W", "doble u": "W", "doble ve": "W", "w": "W",
    "equis": "X", "x": "X",
    "ye": "Y", "i griega": "Y", "y": "Y",
    "zeta": "Z", "ceta": "Z", "z": "Z",
    "cero": "0", "uno": "1", "dos": "2", "tres": "3", "cuatro": "4",
    "cinco": "5", "seis": "6", "siete": "7", "ocho": "8", "nueve": "9",
    "arroba": "@", "punto": ".", "guion": "-", "guión": "-", "guion bajo": "_",
}

_MULTIWORD_LETTER_NAMES = sorted(
    [k for k in SPANISH_LETTER_NAMES if " " in k],
    key=len,
    reverse=True,
)
_SPELLING_INTRO_RE = re.compile(
    r"^(?:(?:bueno|pues|ok|esta bien|está bien|de acuerdo|claro|si|sí)[,\s]+)*"
    r"(?:te\s+lo\s+voy\s+a\s+deletrear|se\s+lo\s+voy\s+a\s+deletrear|te\s+voy\s+a\s+deletrear|"
    r"voy\s+a\s+deletrear(?:lo|la)?|te\s+deletreo|lo\s+deletreo|se\s+deletrea|"
    r"se\s+escribe|letra\s+por\s+letra|por\s+letras|deletreo|deletreado|"
    r"aqu[ií]\s+va|es|ser[ií]a)[:,\s]*",
    flags=re.IGNORECASE,
)
_NON_ANALOGY_FOLLOWERS = {"la", "el", "los", "las", "mi", "tu", "su", "un", "una", "unos", "unas"}


def _strip_accents_lower(value: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFD", value.lower())
        if unicodedata.category(ch) != "Mn"
    )


def _map_letter_token(token: str, allow_digits: bool = False, preserve_case: bool = False) -> Optional[str]:
    low = token.lower()
    if low in ("espacio", "espacios"):
        return " "
    if len(token) == 1 and token.isupper():
        return token
    if allow_digits and token.isdigit():
        return token
    if len(token) == 1 and token.isalpha():
        return token if preserve_case else token.upper()
    mapped = SPANISH_LETTER_NAMES.get(low)
    if mapped and (allow_digits or not mapped.isdigit()):
        return mapped.lower() if (preserve_case and mapped.isalpha()) else mapped
    return None


def normalize_spelled_input(
    text: str,
    allow_digits: bool = False,
    allow_spaces: bool = True,
    preserve_case: bool = False,
) -> str:
    """
    Convierte entradas deletreadas letra por letra en una cadena normalizada.
    Soporta:
    - Letras sueltas y nombres de letras en español (incluyendo homófonos STT como 'eh', 'ah', 've').
    - Frases introductorias ('te lo voy a deletrear ...').
    - Analogías fonéticas ('d de dedo', 'a de árbol', 'm de mamá').
    - Separación explícita con la palabra 'espacio'.
    """
    if not text:
        return text

    # Manejar "X (en) mayúscula" / "(en) mayúscula X" (tanto letra como nombre de letra)
    text_proc = text.strip()
    for name, letter in SPANISH_LETTER_NAMES.items():
        if len(name) > 1 and letter.isalpha():
            text_proc = re.sub(
                rf"\b{re.escape(name)}\s+(?:en\s+)?may[uú]scula\b",
                letter.upper(),
                text_proc,
                flags=re.IGNORECASE,
            )
            text_proc = re.sub(
                rf"\b(?:en\s+)?may[uú]scula\s+{re.escape(name)}\b",
                letter.upper(),
                text_proc,
                flags=re.IGNORECASE,
            )
    text_proc = re.sub(r"\b([a-záéíóúñ])\s+(?:en\s+)?may[uú]scula\b", lambda m: m.group(1).upper(), text_proc, flags=re.IGNORECASE)
    text_proc = re.sub(r"\b(?:en\s+)?may[uú]scula\s+([a-záéíóúñ])\b", lambda m: m.group(1).upper(), text_proc, flags=re.IGNORECASE)
    text_proc = re.sub(r"\b([a-záéíóúñ])\s+(?:en\s+)?min[uú]scula\b", lambda m: m.group(1).lower(), text_proc, flags=re.IGNORECASE)
    text_proc = re.sub(r"\b(?:en\s+)?min[uú]scula\s+([a-záéíóúñ])\b", lambda m: m.group(1).lower(), text_proc, flags=re.IGNORECASE)

    # Quitar frases introductorias de deletreo (hasta 2 pasadas por si se encadenan)
    raw = text_proc
    for _ in range(2):
        stripped = _SPELLING_INTRO_RE.sub("", raw).strip()
        if stripped == raw:
            break
        raw = stripped

    if not raw:
        return text_proc

    # Proteger nombres de letras multipalabra antes de tokenizar (ej. 'i griega' -> 'I', 'doble u' -> 'W')
    for multi in _MULTIWORD_LETTER_NAMES:
        raw = re.sub(rf"\b{re.escape(multi)}\b", SPANISH_LETTER_NAMES[multi], raw, flags=re.IGNORECASE)

    # Soportar multiplicadores hablados para caracteres repetidos ("doble hache" -> "HH", "doble cero" -> "00", "dos veces a" -> "AA")
    def _expand_repeat(match: re.Match) -> str:
        mult_word = match.group(1).lower()
        target_tok = match.group(2)
        mapped = _map_letter_token(target_tok, allow_digits=True, preserve_case=preserve_case)
        if not mapped or mapped == " ":
            return match.group(0)
        count = 3 if mult_word == "triple" else 2
        return " ".join([mapped] * count)

    raw = re.sub(
        r"\b(doble|triple|dos\s+veces)\s+([a-zñáéíóúü0-9]+)\b",
        _expand_repeat,
        raw,
        flags=re.IGNORECASE,
    )

    # Convertir analogías tipo "d de dedo", "a de árbol", "m de mamá" -> letra correspondiente
    def _replace_analogy(match: re.Match) -> str:
        letter_tok = match.group(1)
        word_tok = match.group(2)
        mapped = _map_letter_token(letter_tok, allow_digits=False)
        if not mapped or mapped == " ":
            return match.group(0)
        word_norm = _strip_accents_lower(word_tok)
        if word_norm in _NON_ANALOGY_FOLLOWERS:
            return match.group(0)
        mapped_base = _strip_accents_lower(mapped[0])
        # Aceptar si la palabra empieza con esa letra o si el prefijo es claramente fonético (ej. b/v, c/s/z/k, j/g)
        phonetic_equiv = {
            "b": {"b", "v"}, "v": {"b", "v"},
            "c": {"c", "s", "z", "k", "q"}, "s": {"s", "c", "z"}, "z": {"z", "s", "c"},
            "k": {"k", "c", "q"}, "q": {"q", "k", "c"},
            "g": {"g", "j"}, "j": {"j", "g"},
            "y": {"y", "i", "l"}, "i": {"i", "y"},
            "h": {"h", "a", "e", "i", "o", "u"},
        }
        valid_initials = phonetic_equiv.get(mapped_base, {mapped_base})
        if word_norm and word_norm[0] in valid_initials:
            return mapped
        return match.group(0)

    letter_keys_pattern = "|".join(
        re.escape(k) for k in sorted(SPANISH_LETTER_NAMES.keys(), key=len, reverse=True)
        if " " not in k and not SPANISH_LETTER_NAMES[k].isdigit()
    )
    raw = re.sub(
        rf"\b({letter_keys_pattern})\s+(?:de|como)\s+([a-záéíóúñü]+)\b",
        _replace_analogy,
        raw,
        flags=re.IGNORECASE,
    )

    raw_clean = re.sub(r"[,;:\-]+", " ", raw)
    tokens = [t.strip() for t in raw_clean.split() if t.strip()]
    mapped_tokens: list[str] = []
    for tok in tokens:
        m = _map_letter_token(tok, allow_digits=allow_digits, preserve_case=preserve_case)
        if m is None or (m == " " and not allow_spaces):
            mapped_tokens = []
            break
        mapped_tokens.append(m)

    if len(tokens) >= 2 and mapped_tokens:
        joined = "".join(mapped_tokens)
        return re.sub(r"\s+", " ", joined).strip()

    # Si STT fusionó un par de letras en una sílaba corta (ej. "Pa S T E N" por "p a s t e n"),
    # unir cuando la gran mayoría son letras individuales/nombres de letras y el resto son sílabas cortas.
    if len(tokens) >= 3:
        non_syllable_words = {"mi", "tu", "su", "el", "la", "los", "las", "de", "del", "con", "por", "para", "que", "es", "son", "no", "si", "sí"}
        mapped_mixed: list[str] = []
        letter_hits = 0
        can_join_mixed = True
        for tok in tokens:
            m = _map_letter_token(tok, allow_digits=allow_digits, preserve_case=preserve_case)
            if m is not None and (m != " " or allow_spaces):
                mapped_mixed.append(m)
                if m != " ":
                    letter_hits += 1
            elif tok.isalpha() and 2 <= len(tok) <= 3 and _strip_accents_lower(tok) not in non_syllable_words:
                mapped_mixed.append(tok if preserve_case else tok.upper())
            else:
                can_join_mixed = False
                break
        if can_join_mixed and letter_hits >= 3 and letter_hits * 2 >= len(tokens):
            return re.sub(r"\s+", " ", "".join(mapped_mixed)).strip()

    return text_proc


def _extract_curp_from_text(text: str) -> Tuple[Optional[str], str]:
    """
    Agrupa y normaliza bloques alfanuméricos o deletreados para extraer una CURP válida de 18 caracteres.
    Retorna (curp_valida_o_None, texto_agrupado_en_mayusculas).
    """
    if not text:
        return None, ""
    cleaned = strip_conversational_fillers(text)
    letter_word_names = (
        "hache|ache|efe|eme|ene|ele|ese|erre|ere|jota|zeta|ceta|equis|"
        "doble|triple|cero|uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|"
        "ah|be|ce|de|eh|ge|je|ka|ca|eñe|oh|pe|cu|ku|te|uh|ye"
    )

    def _expand_curp_repeat(match: re.Match) -> str:
        mult_word = match.group(1).lower()
        target_tok = match.group(2)
        low_tok = target_tok.lower()
        if low_tok in {"u", "uve", "ve"}:
            return "W"
        mapped = _map_letter_token(target_tok, allow_digits=True) or target_tok[0]
        count = 3 if mult_word == "triple" else 2
        return mapped * count

    cleaned = re.sub(
        rf"(?<![a-zñáéíóúü])(doble|triple|dos\s*veces)\s*({letter_word_names}|[a-zñ0-9])",
        _expand_curp_repeat,
        cleaned,
        flags=re.IGNORECASE,
    )
    spelled = normalize_spelled_input(cleaned, allow_digits=True, allow_spaces=False)

    # Normalización token por token para mezclas de bloques ("sapr 010416") y nombres de letras ("hache", "cuatro")
    mixed_parts: list[str] = []
    for tok in re.split(r"[\s,;:\-]+", cleaned):
        tok_clean = re.sub(r"[^a-zA-Z0-9ñÑáéíóúÁÉÍÓÚ]", "", tok)
        if not tok_clean:
            continue
        mapped = _map_letter_token(tok_clean, allow_digits=True)
        mixed_parts.append(mapped if mapped is not None else tok_clean)

    candidates = [
        re.sub(r"[^A-Z0-9]", "", cleaned.upper()),
        re.sub(r"[^A-Z0-9]", "", spelled.upper()),
        re.sub(r"[^A-Z0-9]", "", "".join(mixed_parts).upper()),
        re.sub(r"[^A-Z0-9]", "", text.upper()),
    ]
    curp_re = re.compile(r"[A-Z]{4}\d{6}[HMX][A-Z]{5}[A-Z0-9]\d")
    for cand in candidates:
        m = curp_re.search(cand)
        if m:
            return m.group(0), cand

    # Si el micrófono duplicó accidentalmente un carácter (ej. 19 caracteres: SAPR010416HHGNSFFA4 -> FF a F),
    # probar colapsando una repetición adyacente y priorizar códigos de entidad federativa oficiales.
    valid_states = {
        "AS", "BC", "BS", "CC", "CL", "CM", "CS", "CH", "DF", "DG", "GT", "GR",
        "HG", "JC", "MC", "MN", "MS", "NT", "NL", "OC", "PL", "QT", "QR", "SP",
        "SL", "SR", "TC", "TS", "TL", "VZ", "YN", "ZS", "NE",
    }
    strict_curp_re = re.compile(r"^[A-Z]{4}\d{6}[HMX][A-Z]{2}[BCDFGHJKLMNPQRSTVWXYZ]{3}[A-Z0-9]\d$")
    best_dedup: Optional[str] = None
    best_score = -1
    for cand in candidates:
        if 19 <= len(cand) <= 21:
            pool = [cand]
            for _ in range(len(cand) - 18):
                next_pool: list[str] = []
                for item in pool:
                    for idx in range(len(item) - 1):
                        if item[idx] == item[idx + 1]:
                            next_pool.append(item[:idx] + item[idx + 1:])
                pool = next_pool
            for reduced in pool:
                if len(reduced) == 18 and curp_re.match(reduced):
                    score = 0
                    if reduced[11:13] in valid_states:
                        score += 20
                    if strict_curp_re.match(reduced):
                        score += 10
                    if score > best_score:
                        best_score = score
                        best_dedup = reduced
    if best_dedup:
        return best_dedup, best_dedup

    grouped = candidates[2] or candidates[0]
    return None, grouped


def strip_conversational_fillers(text: str, extra_prefixes: Optional[list[str]] = None) -> str:
    """Elimina muletillas y frases introductorias comunes en adultos mayores antes de extraer el dato."""
    if not text:
        return ""
    cleaned = text.strip()
    base_prefixes = [
        "pues mira", "fíjate que", "fijate que", "a ver", "bueno pues", "creo que es",
        "me parece que es", "si no mal recuerdo es", "tengo entendido que es",
        "mi usuario de llave es", "mi usuario es", "el usuario es", "usuario:",
        "mi contraseña es", "mi contrasena es", "micontraseñaes", "micontrasenaes",
        "la contraseña es", "la contrasena es", "lacontraseñaes", "lacontrasenaes",
        "contraseña:", "contrasena:",
        "mi correo electrónico es", "mi correo electronico es", "mi correo es", "el correo es", "correo:",
        "mi número de teléfono es", "mi numero de telefono es", "mi número celular es", "mi numero celular es",
        "mi teléfono es", "mi telefono es", "mi celular es", "mi número es", "mi numero es", "teléfono:", "telefono:",
        "mi código postal es", "mi codigo postal es", "el código postal es", "el codigo postal es", "código postal:", "codigo postal:",
        "mi número de seguridad social es", "mi numero de seguridad social es", "mi seguro es", "mi nss es", "el nss es", "nss:",
        "mi clave curp es", "mi curp es", "la curp es", "curp:",
        "quiero buscar a", "a nombre de", "el profesionista es",
        "pues es", "sería", "seria", "es el", "es la", "es",
    ]
    all_prefixes = sorted(base_prefixes + (extra_prefixes or []), key=len, reverse=True)
    # Aplicar hasta 2 pasadas por si el usuario combina muletillas ("Bueno pues mi usuario es...")
    for _ in range(2):
        for pref in all_prefixes:
            cleaned = re.sub(rf"^{re.escape(pref)}\s*[:,-]?\s*", "", cleaned, flags=re.IGNORECASE).strip()
    return cleaned


def normalize_spoken_email(text: str) -> str:
    """Normaliza correos escritos, dictados o deletreados por voz ('r a f a arroba gmail punto com')."""
    if not text:
        return text
    cleaned = strip_conversational_fillers(text).lower()
    cleaned = re.sub(r"\s+arroba\s+", "@", cleaned)
    cleaned = re.sub(r"\s+punto\s+", ".", cleaned)
    cleaned = re.sub(r"\s+guion\s+bajo\s+", "_", cleaned)
    cleaned = re.sub(r"\s+guion\s+", "-", cleaned)
    cleaned = re.sub(r"\b(gmail|hotmail|outlook|yahoo|live|icloud)\s+(com|mx|es|net)\b", r"\1.\2", cleaned)
    if "@" in cleaned:
        local_part, domain_part = cleaned.split("@", 1)
        local_spelled = normalize_spelled_input(local_part, allow_digits=True, allow_spaces=False).lower()
        domain_spelled = normalize_spelled_input(domain_part, allow_digits=True, allow_spaces=False).lower()
        local_clean = re.sub(r"\s+", "", local_spelled)
        domain_clean = re.sub(r"\s+", "", domain_spelled)
        candidate = f"{local_clean}@{domain_clean}"
        m = re.search(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", candidate)
        if m:
            return m.group(0)
    direct_match = re.search(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", text)
    if direct_match:
        return direct_match.group(0)
    return text


def normalize_digits_from_text(text: str) -> str:
    """Extrae dígitos continuos aun cuando vengan separados por espacios o guiones (ej. '55 1234 5678')."""
    cleaned = strip_conversational_fillers(text)
    digits_only = re.sub(r"[\s\-().]", "", cleaned)
    return digits_only


_ACCENT_TRANSLATION = str.maketrans(
    "áéíóúüÁÉÍÓÚÜàèìòùÀÈÌÒÙâêîôûÂÊÎÔÛ",
    "aeiouuAEIOUUaeiouAEIOUaeiouAEIOU",
)


def _strip_accents_keep_enie(text: str) -> str:
    """Elimina tildes y diéresis para compatibilidad con portales oficiales, conservando la Ñ/ñ."""
    return text.translate(_ACCENT_TRANSLATION)


_OFF_TOPIC_WORDS = {
    "facebook", "youtube", "tiktok", "instagram", "whatsapp", "google", "twitter",
    "netflix", "spotify", "amazon", "clima", "hora", "chiste", "musica", "música",
    "noticias", "futbol", "fútbol", "pizza", "tacos", "cafe", "café", "cerveza",
    "hola", "buenos dias", "buenas tardes", "buenas noches", "gracias", "adios",
    "adiós", "ayuda", "no se", "no sé", "no entiendo", "que es esto", "qué es esto",
    "si", "sí", "no", "ok", "okay", "vale", "listo", "nada", "ninguno", "ninguna",
}


def _is_invalid_person_name(cleaned: str, original_text: str) -> bool:
    """Detecta respuestas fuera de tema, preguntas, dígitos o frases no válidas como nombre/apellido."""
    if not cleaned or len(cleaned) < 2:
        return True
    low_orig = original_text.strip().lower()
    low_clean = cleaned.strip().lower()
    if any(ch.isdigit() for ch in cleaned):
        return True
    if "?" in original_text or "¿" in original_text:
        return True
    if re.match(r"^(?:qu[eé]|c[oó]mo|cu[aá]ndo|d[oó]nde|por\s+qu[eé]|cu[aá]nto|cu[aá]l|qui[eé]n)\b", low_orig):
        return True
    if low_clean in _OFF_TOPIC_WORDS or low_orig in _OFF_TOPIC_WORDS:
        return True
    if len(cleaned.split()) > 5:
        return True
    return False


def clean_given_names(text: str) -> Optional[str]:
    """Extrae únicamente los nombres de pila descartando muletillas conversacionales."""
    if not text:
        return None
    cleaned = normalize_spelled_input(text.strip())
    muletillas = [
        "yo me llamo", "me llamo", "mi nombre es", "yo soy", "soy", 
        "mi nombre de pila es", "nombre de pila:", "nombre completo:", "nombre:",
        "pues me llamo", "hola me llamo", "hola soy", "hola, me llamo", "hola, soy",
        "mis nombres son", "mi nombre sería", "me pusieron", "es", "me dicen",
        "de nombre es", "de nombre", "pila:"
    ]
    sorted_muletillas = sorted(muletillas, key=len, reverse=True)
    for mul in sorted_muletillas:
        pattern = rf"^{re.escape(mul)}\s*"
        cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE).strip()
    
    cleaned = re.sub(r"[.,;:!¡?¿]", "", cleaned).strip()
    cleaned = _strip_accents_keep_enie(cleaned)
    if _is_invalid_person_name(cleaned, text):
        return None
    return cleaned.title()

def clean_paterno(text: str) -> Optional[str]:
    """Extrae únicamente el apellido paterno eliminando prefijos y verbos reflexivos."""
    if not text:
        return None
    cleaned = normalize_spelled_input(text.strip())
    muletillas = [
        "mi primer apellido es", "mi apellido paterno es", "el apellido paterno es",
        "el primer apellido es", "el paterno es", "primer apellido es", "apellido paterno:",
        "primer apellido:", "paterno:", "mi paterno es", "apellido:", "tengo el apellido",
        "de primer apellido", "mi apellido es", "me apellido es", "me apellido",
        "mi apellido", "de apellido", "apellidado", "tengo por apellido",
        "sería", "pues es", "es"
    ]
    sorted_muletillas = sorted(muletillas, key=len, reverse=True)
    for mul in sorted_muletillas:
        pattern = rf"^{re.escape(mul)}\s*"
        cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE).strip()
    
    cleaned = re.sub(r"[.,;:!¡?¿]", "", cleaned).strip()
    cleaned = _strip_accents_keep_enie(cleaned)
    if _is_invalid_person_name(cleaned, text):
        return None
    return cleaned.title()

def clean_materno(text: str) -> Tuple[Optional[str], bool]:
    """Extrae el apellido materno o detecta ausencia legítima."""
    if not text:
        return None, False
    cleaned = text.strip().lower()
    
    patrones_ausencia = [
        r"\bno tengo\b", r"\bno cuento\b", r"\bsin apellido\b", r"\bninguno\b",
        r"\bno hay\b", r"\bno poseo\b", r"^no\b", r"^n/a$", r"^na$", r"^ninguna$"
    ]
    if any(re.search(p, cleaned) for p in patrones_ausencia):
        return "No tiene", True

    muletillas = [
        "mi segundo apellido es", "mi apellido materno es", "el apellido materno es",
        "el segundo apellido es", "el materno es", "segundo apellido es", "apellido materno:",
        "segundo apellido:", "materno:", "mi materno es", "apellido:", "de segundo apellido",
        "de parte de mi mama es", "de parte de mi mamá es", "sería", "pues es", "mi materno es",
        "mi segundo apellido", "segundo apellido", "materno es", "me apellido", "de apellido", "es"
    ]
    raw = normalize_spelled_input(text.strip())
    sorted_muletillas = sorted(muletillas, key=len, reverse=True)
    for mul in sorted_muletillas:
        pattern = rf"^{re.escape(mul)}\s*"
        raw = re.sub(pattern, "", raw, flags=re.IGNORECASE).strip()
    
    raw = re.sub(r"[.,;:!¡?¿]", "", raw).strip()
    raw = _strip_accents_keep_enie(raw)
    if _is_invalid_person_name(raw, text):
        return None, False
    return (raw.title(), False)

def clean_birth_date(text: str) -> Optional[str]:
    """Normaliza de forma determinista la fecha al formato canónico 'DD de [mes] de AAAA'."""
    if not text:
        return None

    raw = normalize_spelled_input(text.strip())
    muletillas = [
        'yo naci el dia', 'yo nací el día', 'yo naci en', 'yo nací en',
        'yo naci el', 'yo nací el', 'yo naci', 'yo nací',
        'naci el dia', 'nací el día', 'naci en', 'nací en',
        'naci el', 'nací el', 'naci', 'nací',
        'el dia', 'el día', 'mi fecha es', 'fecha de nacimiento:', 'fecha:'
    ]
    for mul in muletillas:
        if raw.lower().startswith(mul):
            raw = raw[len(mul):].strip()

    meses_dict = {
        'enero': 1, 'febrero': 2, 'marzo': 3, 'abril': 4,
        'mayo': 5, 'junio': 6, 'julio': 7, 'agosto': 8,
        'septiembre': 9, 'setiembre': 9, 'octubre': 10,
        'noviembre': 11, 'diciembre': 12
    }
    meses_nombres = [
        'enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio',
        'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre'
    ]
    meses_patron = '|'.join(meses_dict.keys())

    def normalize_year(y: int) -> int:
        if y < 100:
            return 2000 + y if y <= 26 else 1900 + y
        return y

    # 1. Patrón con mes en texto
    m_txt = re.search(
        rf"\b([0-3]?\d)\s*(?:de\s+)?({meses_patron})\s*(?:del?\s+|de\s+|\s+)?(\d{{2,4}})\b",
        raw,
        re.IGNORECASE
    )
    if m_txt:
        dia = int(m_txt.group(1))
        mes_num = meses_dict[m_txt.group(2).lower()]
        anio = normalize_year(int(m_txt.group(3)))
        if 1 <= dia <= 31 and 1900 <= anio <= 2026:
            return f"{dia} de {meses_nombres[mes_num - 1]} de {anio}"

    # 2. Patrón numérico con conectores (del, de, /, -, ., espacios)
    m_num = re.search(
        r"\b([0-3]?\d)\s*(?:del?|de|[\/\-\.\s])\s*([0-1]?\d)\s*(?:del?|de|[\/\-\.\s])\s*(\d{2,4})\b",
        raw,
        re.IGNORECASE
    )
    if m_num:
        dia = int(m_num.group(1))
        mes_num = int(m_num.group(2))
        anio = normalize_year(int(m_num.group(3)))
        if 1 <= dia <= 31 and 1 <= mes_num <= 12 and 1900 <= anio <= 2026:
            return f"{dia} de {meses_nombres[mes_num - 1]} de {anio}"

    # 3. Patrón numérico compacto
    m_comp = re.search(r"\b([0-3]\d)([0-1]\d)(\d{2,4})\b", raw)
    if m_comp:
        dia = int(m_comp.group(1))
        mes_num = int(m_comp.group(2))
        anio = normalize_year(int(m_comp.group(3)))
        if 1 <= dia <= 31 and 1 <= mes_num <= 12 and 1900 <= anio <= 2026:
            return f"{dia} de {meses_nombres[mes_num - 1]} de {anio}"

    return None

def clean_mexico_state(text: str) -> Optional[str]:
    """Normaliza el estado al catálogo formal de 32 entidades federativas."""
    if not text:
        return None
    raw = text.lower()

    catalog = {
        "aguascalientes": "Aguascalientes",
        "baja california sur": "Baja California Sur",
        "baja california": "Baja California",
        "campeche": "Campeche",
        "coahuila": "Coahuila",
        "colima": "Colima",
        "chiapas": "Chiapas",
        "chihuahua": "Chihuahua",
        "ciudad de méxico": "Ciudad de México",
        "ciudad de mexico": "Ciudad de México",
        "cdmx": "Ciudad de México",
        "distrito federal": "Ciudad de México",
        "df": "Ciudad de México",
        "durango": "Durango",
        "guanajuato": "Guanajuato",
        "guerrero": "Guerrero",
        "hidalgo": "Hidalgo",
        "jalisco": "Jalisco",
        "estado de méxico": "Estado de México",
        "estado de mexico": "Estado de México",
        "edomex": "Estado de México",
        "méxico": "Estado de México",
        "mexico": "Estado de México",
        "michoacán": "Michoacán",
        "michoacan": "Michoacán",
        "morelos": "Morelos",
        "nayarit": "Nayarit",
        "nuevo león": "Nuevo León",
        "nuevo leon": "Nuevo León",
        "oaxaca": "Oaxaca",
        "puebla": "Puebla",
        "querétaro": "Querétaro",
        "queretaro": "Querétaro",
        "quintana roo": "Quintana Roo",
        "san luis potosí": "San Luis Potosí",
        "san luis potosi": "San Luis Potosí",
        "sinaloa": "Sinaloa",
        "sonora": "Sonora",
        "tabasco": "Tabasco",
        "tamaulipas": "Tamaulipas",
        "tlaxcala": "Tlaxcala",
        "veracruz": "Veracruz",
        "yucatán": "Yucatán",
        "yucatan": "Yucatán",
        "zacatecas": "Zacatecas"
    }

    for key, formal in catalog.items():
        if re.search(rf"\b{re.escape(key)}\b", raw):
            return formal

    return None

def clean_gender(text: str) -> Optional[str]:
    """Identifica y normaliza el género ciudadano (incluyendo No binario)."""
    if not text:
        return None
    raw = text.lower()
    
    no_binarios = [r"\bno[\s\-]*binari[oa]\b", r"\bnb\b", r"^x$", r"\bgenero x\b", r"\bgénero x\b"]
    masculinos = [r"\bhombre\b", r"\bmasculino\b", r"\bvarón\b", r"\bvaron\b", r"\bm\b"]
    femeninos = [r"\bmujer\b", r"\bfemenino\b", r"\bfemenina\b", r"\bf\b"]

    if any(re.search(p, raw) for p in no_binarios):
        return "No binario"
    if any(re.search(p, raw) for p in masculinos):
        return "Hombre"
    if any(re.search(p, raw) for p in femeninos):
        return "Mujer"
    
    return None

def evaluate_confirmation(text: str) -> Optional[bool]:
    """Evalúa respuestas afirmativas o negativas en lenguaje natural de adultos mayores."""
    if not text:
        return None
    raw = text.lower().strip()
    plain = re.sub(r"[.,!¡?¿:;\"']+", "", raw).strip()
    if plain in ("si", "sí"):
        return True
    if plain == "no":
        return False

    negativas = [
        r"\bno\b", r"\bmal\b", r"\bincorrecto\b", r"\bincorrecta\b", r"\bincorrectos\b",
        r"\bcorregir\b", r"\bcambiar\b", r"\berror\b", r"\bfalso\b", r"\bequivocado\b",
        r"\bequivocada\b", r"\bespera\b", r"\bno es correcto\b", r"\bno son correctos\b",
        r"\bno es correcta\b", r"\bno está bien\b", r"\bno esta bien\b", r"\bestá mal\b",
        r"\besta mal\b", r"\bno confirmo\b", r"\bestan mal\b", r"\bestán mal\b",
        r"\bhay un error\b", r"\bme equivoqué\b", r"\bme equivoque\b", r"\bparar\b",
        r"\bson incorrectos\b", r"\bson incorrectas\b", r"\bno son correctos\b", r"\bno son correctas\b",
        r"\bestá incorrecto\b", r"\besta incorrecto\b", r"\bno están bien\b", r"\bno estan bien\b",
        r"\bestán mal\b", r"\bestan mal\b", r"\btienen error\b", r"\btiene error\b", r"\bhay error\b",
        r"\bno tengo\b", r"\bno cuento\b", r"\bno la tengo\b", r"\btodavía no\b",
        r"\btodavia no\b", r"\baún no\b", r"\baun no\b", r"\bninguna\b", r"\bninguno\b", r"\bnegativo\b",
        r"\btampoco\b", r"\bpara nada\b", r"\bno es cierto\b"
    ]
    if any(re.search(p, raw) for p in negativas):
        return False

    afirmativas = [
        r"\bsí\b", r"\bsi\b", r"\bsip\b", r"\bclaro\b", r"\bcorrecto\b", r"\bcorrecta\b",
        r"\bcorrectos\b", r"\bcorrectas\b", r"\badelante\b", r"\bconfirmo\b", r"\bconfirmar\b", r"\bok\b", r"\bproceder\b",
        r"\bexacto\b", r"\bestá bien\b", r"\besta bien\b", r"\bestán bien\b", r"\bestan bien\b",
        r"\basí está bien\b", r"\basi esta bien\b", r"\btodo está bien\b", r"\btodo esta bien\b",
        r"\bes correcta\b", r"\bes correcto\b", r"\bson correctos\b", r"\bson correctas\b", r"\basi es\b",
        r"\basí es\b", r"\btodo es correcto\b", r"\btodo correcto\b", r"\btodo bien\b", r"\bde acuerdo\b",
        r"\bprocede\b", r"\bcontinua\b", r"\bcontinuar\b", r"\blisto\b", r"\bsale\b", r"\bdale\b",
        r"\bya cuento\b", r"\bsí cuento\b", r"\bsi cuento\b", r"\bcuento con\b",
        r"\bya tengo\b", r"\bsí tengo\b", r"\bsi tengo\b", r"\bya la tengo\b",
        r"\bsí la tengo\b", r"\bsi la tengo\b", r"\btengo una\b", r"\btengo cuenta\b",
        r"\bpor supuesto\b", r"\bdesde luego\b", r"\bcomo no\b", r"\bcómo no\b",
        r"\bafirmativo\b", r"\befectivamente\b", r"\bsimón\b", r"\bsimon\b",
        r"\bajá\b", r"\baja\b", r"\bándale\b", r"\bandale\b", r"\bórale\b", r"\borale\b",
        r"\bseguro\b", r"\bperfecto\b"
    ]
    if any(re.search(p, raw) for p in afirmativas):
        return True

    return None

def detect_field_to_correct(text: str) -> Optional[str]:
    """Identifica el campo específico a rectificar."""
    raw = text.lower().strip()

    if any(re.search(rf"\b{re.escape(w)}\b", raw) for w in ["todo", "todos", "completo", "empezar de nuevo", "reiniciar"]):
        return "todo"
    if any(re.search(rf"\b{re.escape(w)}\b", raw) for w in ["segundo apellido", "materno", "apellido materno"]):
        return "segundo_apellido"
    if any(re.search(rf"\b{re.escape(w)}\b", raw) for w in ["primer apellido", "paterno", "apellido paterno"]):
        return "primer_apellido"
    if any(re.search(rf"\b{re.escape(w)}\b", raw) for w in ["apellido", "apellidos"]):
        return "ambiguous_apellido"
    if any(re.search(rf"\b{re.escape(w)}\b", raw) for w in ["nombre", "nombres", "pila"]):
        return "nombres"
    if any(re.search(rf"\b{re.escape(w)}\b", raw) for w in ["fecha", "nacimiento", "cumpleaños", "año", "mes", "dia", "día"]):
        return "fecha"
    if any(re.search(rf"\b{re.escape(w)}\b", raw) for w in ["estado", "entidad", "lugar", "donde naci", "donde nací"]):
        return "estado"
    if any(re.search(rf"\b{re.escape(w)}\b", raw) for w in ["genero", "género", "sexo"]):
        return "genero"

    return None

def has_substantive_inline_value(text: str) -> bool:
    """Verifica si el mensaje contiene un valor sustantivo nuevo o solo nombra el campo."""
    clean = re.sub(r"[.,;:!¡?¿\-\(\)]", " ", text.lower())
    tokens = [t.strip() for t in clean.split() if t.strip()]
    substantive = [t for t in tokens if t not in META_CORRECTION_WORDS]
    return len(substantive) > 0

def extract_inline_correction(field: str, text: str) -> Optional[str]:
    """Extrae el nuevo valor únicamente si el usuario lo incluyó de forma sustantiva."""
    if not has_substantive_inline_value(text):
        return None

    raw = normalize_spelled_input(text.strip())
    m_val = re.search(r"(?:es|sería|seria|debe ser|poner|pon)\s+(.+)$", raw, re.IGNORECASE)
    candidate = m_val.group(1).strip() if m_val else raw

    if field == "segundo_apellido":
        c_val, has_no = clean_materno(candidate)
        if has_no: return "No tiene"
        if c_val and c_val.lower() not in ["segundo apellido", "apellido materno", "materno", "segundo"]:
            return c_val
    elif field == "primer_apellido":
        c_val = clean_paterno(candidate)
        if c_val and c_val.lower() not in ["primer apellido", "apellido paterno", "paterno", "primer", "apellido"]:
            return c_val
    elif field == "nombres":
        c_val = clean_given_names(candidate)
        if c_val and c_val.lower() not in ["nombre", "nombres", "pila"]:
            return c_val
    elif field == "fecha":
        c_val = clean_birth_date(candidate)
        if c_val: return c_val
    elif field == "estado":
        c_val = clean_mexico_state(candidate)
        if c_val: return c_val
    elif field == "genero":
        c_val = clean_gender(candidate)
        if c_val: return c_val

    return None

def format_summary(slots: CurpSlots) -> str:
    """Genera el resumen de validación."""
    return (
        f"• Nombres: {slots.nombres}\n"
        f"• Primer Apellido: {slots.primer_apellido}\n"
        f"• Segundo Apellido: {slots.segundo_apellido or 'N/A'}\n"
        f"• Fecha: {slots.fecha}\n"
        f"• Estado: {slots.estado}\n"
        f"• Género: {slots.genero}"
    )

# ==============================================================================
# DETECCIÓN DE INTENCIONES Y CONEXIÓN RAG
# ==============================================================================

PROCEDURE_GUIDES: Dict[str, Dict[str, object]] = {
    "acta_nacimiento": {
        "name": "Acta de Nacimiento",
        "required_data": ["has_llave_mx"],
        "reply": (
            "Para tramitar tu Acta de Nacimiento en línea necesitas tu Cuenta Llave MX.\n\n"
            "¿Ya cuentas con una Cuenta Llave MX? Indícame si ya tienes una o no."
        ),
    },
    "llave_mx": {
        "name": "Creación de Cuenta Llave MX",
        "required_data": ["curp", "codigo_postal", "correo", "telefono"],
        "reply": (
            "Para crear tu Cuenta Llave MX, dime por favor tu CURP de 18 caracteres. "
            "Si prefieres, puedes deletrearlo letra por letra."
        ),
    },
    "semanas_imss": {
        "name": "Semanas Cotizadas del IMSS",
        "required_data": ["curp", "nss", "correo", "telefono"],
        "reply": (
            "Para solicitar tu Constancia de Semanas Cotizadas del IMSS necesitas cuatro datos: "
            "tu CURP de 18 caracteres, tu Número de Seguridad Social (NSS) de 11 dígitos, "
            "tu correo electrónico y tu número de teléfono celular registrado en el IMSS a 10 dígitos. "
            "¿Ya cuentas con ellos?"
        ),
    },
    "nss": {
        "name": "Número de Seguridad Social",
        "required_data": ["curp", "correo"],
        "reply": (
            "Para localizar o tramitar tu Número de Seguridad Social (NSS), dime tu CURP y tu correo electrónico, "
            "o di 'mostrar documento' si tienes algún documento con tu CURP a la mano. "
            "Toma en cuenta que al mostrar el documento solo se tomará tu CURP y después tendrás que proporcionar tu correo electrónico."
        ),
    },
    "pasaporte": {
        "name": "Pasaporte SRE",
        "required_data": ["curp", "vigencia_anios", "es_inapam"],
        "reply": (
            "Para calcular el costo oficial de tu Pasaporte y orientarte con tu cita, indícame qué vigencia deseas "
            "(3, 6 o 10 años) y si cuentas con credencial INAPAM para aplicar el 50% de descuento."
        ),
    },
    # Deshabilitado momentáneamente por enfoque poblacional:
    # "cedula_profesional": {
    #     "name": "Cédula Profesional SEP",
    #     "required_data": ["nombres", "primer_apellido"],
    #     "reply": (
    #         "Puedo ayudarte a consultar tu registro de Cédula Profesional ante la SEP. "
    #         "Por favor, dime tu nombre completo con tu primer apellido para realizar la búsqueda."
    #     ),
    # },
}


def detect_procedure_intent(text: str) -> Optional[str]:
    """Identifica cuál de los trámites federales solicita el usuario."""
    low = text.lower()
    if any(k in low for k in [
        "número de seguridad social", "numero de seguridad social",
        "localizar mi nss", "sacar mi nss", "tramitar nss", "obtener nss",
        "no tengo nss", "no conozco mi nss", "no se mi nss", "no sé mi nss",
        "asignación de nss", "asignacion de nss", "nss (imss)", "tramitar o localizar mi número de seguridad social"
    ]):
        return "nss"
    if any(k in low for k in ["imss", "semanas cotizadas", "cotizadas", "seguro social"]) or re.search(r"\b(?:ims|inms)\b", low):
        return "semanas_imss"
    if any(k in low for k in ["curp", "clave única", "clave unica"]) or (
        re.search(r"\b(?:cuerpo|cur|corp|curt|kurt)\b", low)
        and any(ctx in low for ctx in ["mi ", "un ", "el ", "la ", "quiero", "necesito", "sacar", "tramitar", "consultar", "obtener"])
    ):
        return "curp"
    if any(k in low for k in ["llave mx", "llave.gob", "cuenta llave", "crear llave"]):
        return "llave_mx"
    if any(k in low for k in ["acta", "nacimiento"]):
        return "acta_nacimiento"
    if any(k in low for k in ["pasaporte", "pasa porte", "sre", "inapam"]):
        return "pasaporte"
    # Deshabilitado momentáneamente por enfoque poblacional
    # if any(k in low for k in ["cédula", "cedula", "profesional", "sep", "profesionistas"]):
    #     return "cedula_profesional"
    if "nss" in low:
        return "nss"
    return None


def _is_normative_question(text: str) -> bool:
    """Detecta si el usuario hace una pregunta informativa sobre requisitos, costos o pasos."""
    low = text.lower().strip()
    question_markers = [
        "?", "¿", "cuanto cuesta", "cuánto cuesta", "costo", "precio", "tarifa",
        "requisito", "requisitos", "que necesito", "qué necesito", "como se", "cómo se",
        "donde", "dónde", "horario", "descuento", "tiempo", "vigencia", "que es", "qué es",
    ]
    return any(m in low for m in question_markers)


def _answer_with_rag(query: str, api_key: str) -> Tuple[Optional[str], list[str], bool]:
    """Consulta el servicio RAG y opcionalmente sintetiza con Groq."""
    context_text = ""
    sources = ["gob.mx"]
    try:
        from app.services.rag.rag_service import rag_service
        results = rag_service.retrieve_context(query)
        if results:
            context_text = "\n\n".join(item["text"] for item in results[:2])
            sources = list({item.get("source", "normativa_oficial") for item in results})
    except Exception as e:
        logger.warning(f"RAG no disponible en este entorno ({e}).")

    if api_key and "invalid" not in api_key.lower() and not nlp_engine.client == "FORCE_OFFLINE":
        try:
            client = Groq(api_key=api_key)
            sys_prompt = (
                "Eres GovAssist Core, un asistente virtual accesible de trámites federales en México "
                "(CURP, Acta de Nacimiento, Semanas Cotizadas IMSS, Pasaporte SRE). "
                "Responde con lenguaje claro, empático y breve para adultos mayores. "
                f"Usa exclusivamente este contexto normativo si es relevante:\n{context_text or 'Sin contexto adicional.'}"
            )
            res = client.chat.completions.create(
                model=os.getenv("GROQ_LLM_MODEL", "llama-3.3-70b-versatile"),
                messages=[
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": query},
                ],
                temperature=0.2,
            )
            return res.choices[0].message.content.strip(), sources, False
        except Exception as e:
            logger.warning(f"Fallo Groq en consulta informativa ({e}). Usando contexto local.")

    if context_text:
        snippet = context_text[:600].strip()
        return f"De acuerdo con la normativa oficial:\n\n{snippet}", sources, True

    return None, sources, True


# ==============================================================================
# CONTROLADOR PRINCIPAL DEL MOTOR CONVERSACIONAL (FastAPI Service)
# ==============================================================================

def process_chat_turn(messages_history: list, session_id: str = "default_session") -> Dict[str, object]:
    """Procesa un turno conversacional devolviendo la respuesta y metadatos estructurados."""
    result = _process_chat_turn_core(messages_history, session_id=session_id)
    state = SESSION_STATES.get(session_id)
    if state and result.get("action") == "execute_rpa" and result.get("detected_intent") in ("curp", "nss"):
        if state.pending_followup_procedures:
            next_proc = state.pending_followup_procedures.pop(0)
            result["post_rpa_command"] = f"__chain_next__:{next_proc}"
        elif state.return_to_procedure == "semanas_imss":
            state.return_to_procedure = None
            result["post_rpa_command"] = "__chain_return__:semanas_imss"
    return result


def _process_chat_turn_core(messages_history: list, session_id: str = "default_session") -> Dict[str, object]:
    """Núcleo del turno conversacional devolviendo la respuesta y metadatos estructurados."""
    api_key = os.getenv("GROQ_API_KEY", "")
    is_offline = nlp_engine.client is None and (not api_key or "invalid" in api_key.lower())

    last_msg_obj = messages_history[-1] if messages_history else None
    last_msg = getattr(last_msg_obj, "content", str(last_msg_obj)).strip() if last_msg_obj else ""
    msg_lower = last_msg.lower()

    # 1. PURGA EXPLÍCITA (LGPDPPSO)
    if any(w in msg_lower for w in ['cancelar', 'reiniciar', 'salir', 'borrar', 'empezar de nuevo']):
        if session_id in SESSION_STATES:
            del SESSION_STATES[session_id]
        return {
            "reply": "He reiniciado la consulta por seguridad. ¿En qué trámite federal te puedo ayudar hoy (CURP, Acta, IMSS, Pasaporte)?",
            "detected_intent": None,
            "required_data": [],
            "is_fallback": True,
            "sources": ["GovAssist Core Engine"],
        }

    # 2. INICIALIZACIÓN DE ESTADO EFÍMERO
    if session_id not in SESSION_STATES:
        SESSION_STATES[session_id] = SessionState()

    state = SESSION_STATES[session_id]

    # Encadenamiento automático al terminar un trámite previo (CURP / NSS -> segundo trámite o regreso a Semanas Cotizadas)
    if last_msg == "__chain_next__:nss":
        state.status = "collecting_procedure"
        state.intent = "nss"
        state.procedure_data = {}
        return {
            "reply": (
                "¡Excelente, ya terminamos con tu CURP! Ahora pasemos al segundo trámite para obtener tu Número de Seguridad Social (NSS). "
                "Dime tu CURP y tu correo electrónico, o di 'mostrar documento' si tienes algún documento con tu CURP a la mano. "
                "Toma en cuenta que al mostrar el documento solo se tomará tu CURP y después tendrás que proporcionar tu correo electrónico."
            ),
            "detected_intent": "nss",
            "required_data": ["curp", "correo"],
            "is_fallback": is_offline,
            "sources": ["serviciosdigitales.imss.gob.mx"],
        }
    if last_msg == "__chain_next__:curp":
        state.status = "collecting_curp_method"
        state.intent = "curp"
        state.slots = CurpSlots()
        state.procedure_data = {}
        return {
            "reply": (
                "¡Excelente, ya terminamos con tu NSS! Ahora pasemos al segundo trámite para obtener tu CURP. "
                "Para consultar tu CURP tienes tres opciones: 1. Decirme tu clave CURP si ya la tienes. "
                "2. Decir 'tengo mi INE' o 'mostrar documento' para usar la cámara. 3. Dar tus datos personales paso a paso. ¿Cuál opción prefieres?"
            ),
            "detected_intent": "curp",
            "required_data": [],
            "is_fallback": is_offline,
            "sources": ["gob.mx/curp"],
        }
    if last_msg == "__chain_return__:semanas_imss":
        state.status = "collecting_procedure"
        state.intent = "semanas_imss"
        state.procedure_data = {"_imss_stage": "choosing_input_method"}
        return {
            "reply": (
                "¡Listo! Ya obtuviste los datos necesarios, así que ya puedes continuar con tu trámite de Semanas Cotizadas del IMSS. "
                "¿Cómo prefieres ingresar tus datos? Puedes decir 'mostrar documento' si tienes un documento donde aparezcan tu CURP y tu NSS "
                "(recuerda que después de extraerlos igual te pediré tu correo electrónico), o decir 'decir mis datos' para dármelos paso a paso."
            ),
            "detected_intent": "semanas_imss",
            "required_data": ["curp", "nss", "correo"],
            "is_fallback": is_offline,
            "sources": ["imss.gob.mx"],
        }

    # Detección de equivocación o solicitud explícita de cambiar de trámite en cualquier momento
    detected = detect_procedure_intent(last_msg)
    wrong_procedure_phrases = [
        "me equivoque", "me equivoqué", "ese no era", "no es ese", "cambiar de tramite",
        "cambiar de trámite", "otro tramite", "otro trámite", "tramite equivocado",
        "trámite equivocado", "no era este", "regresar al menu", "regresar al menú", "elegir otro"
    ]
    if any(p in msg_lower for p in wrong_procedure_phrases) and state.status != "idle":
        state.slots = CurpSlots()
        state.procedure_data = {}
        state.correcting_field = None
        state.last_prompted_slot = None
        state.status = "idle"
        state.intent = None
        if not detected:
            return {
                "reply": (
                    "No hay problema, cambiamos de trámite. ¿En cuál de estos trámites te puedo ayudar ahora: "
                    "CURP, Acta de Nacimiento, Llave MX, Semanas Cotizadas del IMSS, Número de Seguridad Social (NSS) "
                    "o Pasaporte?"
                ),
                "detected_intent": None,
                "required_data": [],
                "is_fallback": True,
                "sources": ["GovAssist Core Engine"],
            }

    # Detección de cambio o inicio explícito de cualquiera de los trámites (sin importar estado previo)
    explicit_start_verbs = [
        "quiero", "necesito", "tramitar", "consultar", "sacar", "validar", "obtener", "información", "informacion"
    ]
    is_explicit_switch = bool(
        detected
        and any(v in msg_lower for v in explicit_start_verbs)
        and (
            state.status in ("idle", "confirmed", "collecting_procedure")
            or detected != state.intent
        )
    )

    if state.status == "idle" or state.status == "confirmed" or is_explicit_switch:
        if state.status == "confirmed" or is_explicit_switch:
            state.slots = CurpSlots()
            state.procedure_data = {}
            state.correcting_field = None
            state.last_prompted_slot = None
            state.status = "idle"

        if detected:
            state.intent = detected

        # Si es una pregunta informativa (ej. costos, requisitos), responder vía RAG primero
        if _is_normative_question(last_msg) and not any(
            w in msg_lower for w in ['quiero mi curp', 'necesito mi curp', 'sacar mi curp', 'tramitar curp', 'consultar mi curp']
        ):
            rag_reply, sources, used_fallback = _answer_with_rag(last_msg, api_key)
            if rag_reply:
                return {
                    "reply": rag_reply,
                    "detected_intent": detected or state.intent,
                    "required_data": [],
                    "is_fallback": used_fallback,
                    "sources": sources,
                }

        # Si solicita alguno de los otros 4 trámites federales
        if detected in PROCEDURE_GUIDES:
            state.status = "collecting_procedure"
            state.intent = detected
            if detected == "semanas_imss":
                state.procedure_data["_imss_stage"] = "awaiting_req_confirm"
            guide = PROCEDURE_GUIDES[detected]
            payload: Dict[str, object] = {
                "reply": str(guide["reply"]),
                "detected_intent": detected,
                "required_data": list(guide["required_data"]),
                "is_fallback": is_offline,
                "sources": ["gob.mx", "GovAssist Core Engine"],
            }
            if guide.get("follow_up_reply"):
                payload["follow_up_reply"] = str(guide["follow_up_reply"])
            return payload

        # Si solicita CURP, activar FSM de recolección o consulta directa por clave
        if detected == "curp":
            curp_match = re.search(r"\b[A-Z]{4}\d{6}[HM][A-Z]{5}[A-Z0-9]\d\b", last_msg.upper())
            if curp_match:
                clave = curp_match.group(0)
                state.status = "confirming_curp_clave"
                state.intent = "curp"
                state.procedure_data["curp_clave"] = clave
                return {
                    "reply": (
                        f"Capturé tu clave CURP como: {clave}. "
                        "¿Es correcta? Indícame si es correcta o si necesitas corregirla."
                    ),
                    "detected_intent": "curp",
                    "required_data": ["confirm_curp"],
                    "is_fallback": is_offline,
                    "sources": ["gob.mx/curp"],
                }
            state.status = "choosing_input_method"
            state.intent = "curp"
            state.greeted = True
            return {
                "reply": (
                    "Para consultar tu CURP tienes tres opciones:\n"
                    "1. Decirme tu clave CURP si ya la tienes.\n"
                    "2. Decir 'tengo mi INE' o 'mostrar documento' para usar la cámara.\n"
                    "3. Dar tus datos personales paso a paso.\n\n"
                    "¿Cuál opción prefieres?"
                ),
                "detected_intent": "curp",
                "required_data": ["metodo_captura"],
                "is_fallback": True,
                "sources": ["gob.mx/curp"],
            }

        # Mensaje general sin intención clara: solo invocar RAG si es pregunta informativa real
        if _is_normative_question(last_msg):
            rag_reply, sources, used_fallback = _answer_with_rag(last_msg, api_key)
            if rag_reply:
                return {
                    "reply": rag_reply,
                    "detected_intent": detected,
                    "required_data": [],
                    "is_fallback": used_fallback,
                    "sources": sources,
                }
        if re.search(
            r"\b(hola|buenos\s+d[ií]as|buenas\s+tardes|buenas\s+noches|buen\s+d[ií]a|qu[eé]\s+tal|c[oó]mo\s+est[aá]s|saludos|hey)\b",
            msg_lower,
        ):
            return {
                "reply": (
                    "¡Hola! Qué gusto saludarte. "
                    "¿Con qué trámite te gustaría empezar hoy? Puedo ayudarte con: "
                    "CURP, Acta de Nacimiento, Semanas Cotizadas del IMSS, Número de Seguridad Social (NSS) o Pasaporte."
                ),
                "detected_intent": None,
                "required_data": [],
                "is_fallback": True,
                "sources": ["GovAssist Core Engine"],
            }
        return {
            "reply": (
                "No logré escuchar bien qué trámite necesitas. "
                "Puedo ayudarte con: CURP, Acta de Nacimiento, Semanas Cotizadas del IMSS, Número de Seguridad Social (NSS) o Pasaporte. "
                "¿Cuál te gustaría realizar?"
            ),
            "detected_intent": None,
            "required_data": [],
            "is_fallback": True,
            "sources": ["GovAssist Core Engine"],
        }

    # Selección de método de entrada para CURP (CURP anterior / INE con cámara / datos personales)
    if state.status == "choosing_input_method":
        camera_triggers = [
            "ine", "credencial", "elector", "curp anterior", "documento",
            "licencia", "cartilla", "pasaporte", "camara", "cámara",
            "foto", "fotografia", "fotografía", "pantalla", "mostrar", "escanear"
        ]
        if any(t in msg_lower for t in camera_triggers):
            state.status = "collecting"
            state.last_prompted_slot = "nombres"
            return {
                "reply": (
                    "¡Perfecto! Abriendo la cámara. Por favor muestra cualquier documento oficial que tenga tu CURP "
                    "(como tu INE, CURP anterior, licencia o acta) frente a la pantalla para extraer tu CURP automáticamente."
                ),
                "detected_intent": "curp",
                "required_data": [],
                "is_fallback": True,
                "sources": ["gob.mx/curp"],
                "action": "open_camera",
            }

        clave_found, _ = _extract_curp_from_text(last_msg)
        if clave_found:
            state.status = "confirming_curp_clave"
            state.intent = "curp"
            state.procedure_data["curp_clave"] = clave_found
            return {
                "reply": (
                    f"Capturé tu clave CURP como: {clave_found}. "
                    "¿Es correcta? Indícame si es correcta o si necesitas corregirla."
                ),
                "detected_intent": "curp",
                "required_data": ["confirm_curp"],
                "is_fallback": is_offline,
                "sources": ["gob.mx/curp"],
            }

        datos_triggers = [
            "datos", "personales", "paso a paso", "opción 3", "opcion 3", "tercera", "tres", "no la tengo", "no tengo"
        ]
        clave_triggers = [
            "clave", "decir", "dictar", "te la digo", "te lo digo", "te la dicto", "te lo dicto",
            "voy a decir", "voy a dictar", "escribir", "ya la tengo", "la tengo", "tengo mi curp",
            "tengo curp", "mi curp", "opción 1", "opcion 1", "primera", "uno"
        ]
        if any(t in msg_lower for t in clave_triggers) and not any(t in msg_lower for t in datos_triggers):
            state.status = "awaiting_curp_clave"
            return {
                "reply": (
                    "Perfecto. Por favor dime, deletrea o escribe tu clave CURP de 18 caracteres. "
                    "Si lleva letras o números iguales seguidos (como HH o 00), di 'doble hache' o haz una breve pausa entre cada uno."
                ),
                "detected_intent": "curp",
                "required_data": ["curp"],
                "is_fallback": True,
                "sources": ["gob.mx/curp"],
            }

        if any(t in msg_lower for t in datos_triggers):
            state.status = "collecting"
            state.last_prompted_slot = "nombres"
            return {
                "reply": "Perfecto, lo haremos con tus datos personales paso a paso. Por favor, dime tu nombre o nombres de pila (sin apellidos).",
                "detected_intent": "curp",
                "required_data": ["nombres"],
                "is_fallback": True,
                "sources": ["gob.mx/curp"],
            }

        return {
            "reply": (
                "Eso no corresponde a las opciones para consultar tu CURP. "
                "Por favor dime cuál prefieres: 1. Decir tu clave CURP, 2. Decir 'tengo mi INE' para usar la cámara, o 3. Dar tus datos personales."
            ),
            "detected_intent": "curp",
            "required_data": ["metodo_captura"],
            "is_fallback": True,
            "sources": ["gob.mx/curp"],
        }

    # Espera de clave CURP dictada/deletreada/escrita tras elegir opción 1
    if state.status == "awaiting_curp_clave":
        if any(t in msg_lower for t in ["ine", "credencial", "camara", "cámara", "documento", "mostrar"]):
            state.status = "collecting"
            state.last_prompted_slot = "nombres"
            return {
                "reply": (
                    "¡Perfecto! Abriendo la cámara. Por favor presenta tu credencial de elector (INE) o documento "
                    "frente a la pantalla para capturar la fotografía y extraer tus datos automáticamente."
                ),
                "detected_intent": "curp",
                "required_data": [],
                "is_fallback": True,
                "sources": ["gob.mx/curp"],
                "action": "open_camera",
            }
        if any(t in msg_lower for t in ["datos", "personales", "paso a paso", "no la tengo", "mejor no"]):
            state.status = "collecting"
            state.last_prompted_slot = "nombres"
            return {
                "reply": "De acuerdo, lo haremos con tus datos personales paso a paso. Por favor, dime tu nombre o nombres de pila (sin apellidos).",
                "detected_intent": "curp",
                "required_data": ["nombres"],
                "is_fallback": True,
                "sources": ["gob.mx/curp"],
            }

        clave_found, grouped_curp = _extract_curp_from_text(last_msg)
        if clave_found:
            state.status = "confirming_curp_clave"
            state.intent = "curp"
            state.procedure_data["curp_clave"] = clave_found
            return {
                "reply": (
                    f"Capturé tu clave CURP como: {clave_found}. "
                    "¿Es correcta? Indícame si es correcta o si necesitas corregirla."
                ),
                "detected_intent": "curp",
                "required_data": ["confirm_curp"],
                "is_fallback": is_offline,
                "sources": ["gob.mx/curp"],
            }

        grouped_hint = f" Solo capturé {len(grouped_curp)} caracteres ({grouped_curp}) y deben ser 18." if grouped_curp else ""
        return {
            "reply": (
                f"No logré completar los 18 caracteres válidos de tu CURP.{grouped_hint} "
                "Por favor vuelve a dictarla o deletrearla completa, o di 'datos personales' si prefieres dar tus datos paso a paso."
            ),
            "detected_intent": "curp",
            "required_data": ["curp"],
            "is_fallback": True,
            "sources": ["gob.mx/curp"],
        }

    # Confirmación de clave CURP dictada antes de abrir la guía y el portal de gob.mx
    if state.status == "confirming_curp_clave":
        clave = str(state.procedure_data.get("curp_clave", "")).strip()
        decision = evaluate_confirmation(last_msg)
        new_clave, _ = _extract_curp_from_text(last_msg)

        if decision is True and clave:
            state.status = "idle"
            state.procedure_data.pop("curp_clave", None)
            return {
                "reply": (
                    f"Clave CURP confirmada ({clave}). "
                    "Estamos conectando con el portal oficial de gob.mx para realizar tu consulta por clave. "
                    "Cuando se abra la ventana, primero haz clic en la casilla del captcha ('No soy un robot') y después haz clic en 'Buscar'."
                ),
                "detected_intent": "curp",
                "required_data": [],
                "is_fallback": is_offline,
                "sources": ["gob.mx/curp"],
                "action": "execute_rpa",
                "rpa_endpoint": "/rpa/curp/clave",
                "rpa_payload": {"curp": clave, "session_id": session_id},
            }

        if new_clave and new_clave != clave:
            state.procedure_data["curp_clave"] = new_clave
            return {
                "reply": (
                    f"Actualicé tu clave CURP a: {new_clave}. "
                    "¿Es correcta ahora? Indícame si es correcta o si necesitas corregirla."
                ),
                "detected_intent": "curp",
                "required_data": ["confirm_curp"],
                "is_fallback": is_offline,
                "sources": ["gob.mx/curp"],
            }

        if decision is False or any(w in msg_lower for w in ["corregir", "cambiar", "mal", "error", "equivocado", "equivocada"]):
            state.status = "awaiting_curp_clave"
            state.procedure_data.pop("curp_clave", None)
            return {
                "reply": "De acuerdo, vamos a corregirla. Por favor vuelve a dictar, deletrear o escribir tu clave CURP de 18 caracteres.",
                "detected_intent": "curp",
                "required_data": ["curp"],
                "is_fallback": True,
                "sources": ["gob.mx/curp"],
            }

        return {
            "reply": f"Eso no corresponde a una confirmación. ¿Es correcta tu clave CURP ({clave})? Indícame si es correcta o si deseas corregirla.",
            "detected_intent": "curp",
            "required_data": ["confirm_curp"],
            "is_fallback": True,
            "sources": ["gob.mx/curp"],
        }

    # Si el usuario envía datos extraídos por fotografía (OCR experimental), lanzar consulta directa (ya validada en cámara)
    if last_msg.startswith("Datos extraídos de mi") and state.status == "collecting":
        if state.intent == "curp":
            clave_ocr, _ = _extract_curp_from_text(last_msg)
            if clave_ocr:
                state.status = "idle"
                state.procedure_data.pop("curp_clave", None)
                return {
                    "reply": (
                        f"Clave CURP confirmada ({clave_ocr}). "
                        "Estamos conectando con el portal oficial de gob.mx para realizar tu consulta por clave."
                    ),
                    "detected_intent": "curp",
                    "required_data": [],
                    "is_fallback": is_offline,
                    "sources": ["gob.mx/curp"],
                    "action": "execute_rpa",
                    "rpa_endpoint": "/rpa/curp/clave",
                    "rpa_payload": {"curp": clave_ocr, "session_id": session_id},
                }
        _apply_ocr_text_to_curp_slots(last_msg, state.slots)

    # Manejo de captura multi-turno para Acta, IMSS, Pasaporte y Cédula
    if state.status == "collecting_procedure":
        camera_triggers = [
            "mostrar documento", "tengo mi ine", "tengo ine", "abrir camara", "abrir cámara",
            "camara", "cámara", "tomar foto", "foto", "fotografia", "fotografía",
            "escanear", "frente a la pantalla", "licencia", "cartilla"
        ]
        wants_camera_doc = bool(
            re.search(r"\b(?:mostrar|ense[ñn]ar|usar|tengo)\s+(?:un|una|mi|el)?\s*(?:documento|ine|credencial)\b", msg_lower)
        )
        if wants_camera_doc or any(t in msg_lower for t in camera_triggers):
            camera_reply = (
                "¡Perfecto! Abriendo la cámara. Muestra tu constancia de semanas cotizadas anterior u otro documento donde aparezcan tu CURP y tu NSS frente a la pantalla para extraerlos."
                if state.intent == "semanas_imss"
                else "¡Perfecto! Abriendo la cámara. Muestra cualquier documento que tenga tu CURP frente a la pantalla para extraerla."
            )
            return {
                "reply": camera_reply,
                "detected_intent": state.intent,
                "required_data": [],
                "is_fallback": True,
                "sources": ["GovAssist Core Engine"],
                "action": "open_camera",
            }
        return _handle_other_procedure_turn(state, last_msg, session_id, is_offline)

    # REINICIO AL DETECTAR INICIO DE TRÁMITE DE CURP
    if any(w in msg_lower for w in ['quiero mi curp', 'necesito mi curp', 'sacar mi curp', 'tramitar curp', 'quiero un curp', 'necesito un curp', 'sacar curp', 'quiero consultar mi curp']):
        state.slots = CurpSlots()
        state.status = "collecting"
        state.intent = "curp"
        state.greeted = True
        state.last_prompted_slot = "nombres"
        return {
            "reply": "Para consultar tu CURP por datos personales, dime por favor tu nombre o nombres de pila (sin apellidos).",
            "detected_intent": "curp",
            "required_data": ["nombres"],
            "is_fallback": True,
            "sources": ["gob.mx/curp"],
        }

    # Para la máquina de estados de CURP, delegar al flujo determinista/NER existente
    reply_text = _run_curp_fsm(state, last_msg, api_key)
    missing = [
        slot for slot in ["nombres", "primer_apellido", "segundo_apellido", "fecha", "estado", "genero"]
        if not getattr(state.slots, slot)
    ]

    response_payload: Dict[str, object] = {
        "reply": reply_text,
        "detected_intent": state.intent or "curp",
        "required_data": missing,
        "is_fallback": is_offline,
        "sources": ["gob.mx/curp", "GovAssist Core Engine"],
    }

    if state.status == "confirmed":
        response_payload["action"] = "execute_rpa"
        response_payload["rpa_endpoint"] = "/rpa/curp/datos"
        response_payload["rpa_payload"] = {
            "nombres": state.slots.nombres or "",
            "primer_apellido": state.slots.primer_apellido or "",
            "segundo_apellido": state.slots.segundo_apellido or "No tiene",
            "fecha_nacimiento": state.slots.fecha or "",
            "genero": state.slots.genero or "Hombre",
            "estado": state.slots.estado or "Ciudad de México",
            "session_id": session_id,
        }
        # Reiniciar estado tras confirmar para no contaminar trámites posteriores
        state.status = "idle"
        state.slots = CurpSlots()
        state.last_prompted_slot = None

    return response_payload


def _apply_ocr_text_to_curp_slots(text: str, slots: CurpSlots) -> None:
    """Extrae pares clave:valor provenientes del módulo OCR experimental hacia CurpSlots."""
    pairs = re.findall(r"(nombres|primer_apellido|segundo_apellido|fecha_nacimiento|estado|genero)\s*:\s*([^,]+)", text, re.IGNORECASE)
    for key, raw_val in pairs:
        k = key.lower().strip()
        v = raw_val.strip()
        if not v or v.lower() == "null":
            continue
        if k == "nombres":
            c = clean_given_names(v)
            if c: slots.nombres = c
        elif k == "primer_apellido":
            c = clean_paterno(v)
            if c: slots.primer_apellido = c
        elif k == "segundo_apellido":
            c, has_no = clean_materno(v)
            slots.segundo_apellido = "No tiene" if has_no else c
        elif k == "fecha_nacimiento":
            c = clean_birth_date(v)
            if c: slots.fecha = c
        elif k == "estado":
            c = clean_mexico_state(v)
            if c: slots.estado = c
        elif k == "genero":
            c = clean_gender(v)
            if c: slots.genero = c


def _parse_acta_llave_password(text: str) -> str:
    """Normaliza la contraseña dictada en Acta de Nacimiento preservando espacios reales, 'espacio', mayúsculas y caracteres especiales."""
    cleaned = strip_conversational_fillers(text)
    if not cleaned:
        return ""

    tokens = re.split(r"\s+", cleaned.strip())
    spelling_keywords = {
        "espacio", "mayuscula", "mayúscula", "mayusculas", "mayúsculas",
        "minuscula", "minúscula", "minusculas", "minúsculas",
        "arroba", "punto", "coma", "guion", "guión", "menos", "mas", "más",
        "asterisco", "gato", "numeral", "pesos", "porcentaje", "igual",
    }
    single_letter_count = sum(1 for t in tokens if len(t) == 1 and t.isalpha())
    has_spelling_kw = any(t.lower() in spelling_keywords for t in tokens)

    # Si no está deletreando letra por letra ni usando palabras clave de dictado (ej. escribió "CORReos 1"), conservar espacios reales tal cual
    if not has_spelling_kw and single_letter_count < 2:
        return cleaned.strip()

    pre = normalize_spelled_input(cleaned, allow_digits=True, allow_spaces=True, preserve_case=True)
    if pre != cleaned and "espacio" not in pre.lower():
        return pre

    symbols = {
        "arroba": "@", "punto": ".", "coma": ",", "guion": "-", "guión": "-",
        "menos": "-", "mas": "+", "más": "+", "asterisco": "*", "gato": "#",
        "numeral": "#", "pesos": "$", "porcentaje": "%", "igual": "=",
    }
    out: list[str] = []
    pending_upper = False
    pending_lower = False
    for tok in tokens:
        low = tok.lower()
        if low in {"en"}:
            continue
        if low in {"mayuscula", "mayúscula", "mayusculas", "mayúsculas"}:
            if out and out[-1].isalpha():
                out[-1] = out[-1].upper()
            else:
                pending_upper = True
            continue
        if low in {"minuscula", "minúscula", "minusculas", "minúsculas"}:
            if out and out[-1].isalpha():
                out[-1] = out[-1].lower()
            else:
                pending_lower = True
            continue
        if low == "espacio":
            out.append(" ")
            pending_upper = pending_lower = False
            continue
        if low in symbols:
            out.append(symbols[low])
            pending_upper = pending_lower = False
            continue
        mapped = _map_letter_token(tok, allow_digits=True, preserve_case=True)
        val = mapped if mapped is not None else tok
        if pending_upper:
            val = val.upper()
        elif pending_lower:
            val = val.lower()
        out.append(val)
        pending_upper = pending_lower = False
    return "".join(out)


def _handle_other_procedure_turn(
    state: SessionState,
    last_msg: str,
    session_id: str,
    is_offline: bool,
) -> Dict[str, object]:
    """Recopila los datos mínimos para Acta, IMSS, Pasaporte o Cédula y dispara el endpoint RPA."""
    intent = state.intent
    pdata = state.procedure_data
    cleaned_input = strip_conversational_fillers(last_msg)
    spelled_alnum = normalize_spelled_input(cleaned_input, allow_digits=True)
    spelled_email = normalize_spoken_email(last_msg)
    digits_compact = normalize_digits_from_text(last_msg)
    curp_found, _ = _extract_curp_from_text(last_msg)
    if curp_found:
        pdata["curp"] = curp_found

    if intent == "acta_nacimiento":
        # Paso 1: Verificar si cuenta con Llave MX
        if "has_llave_mx" not in pdata:
            decision = evaluate_confirmation(last_msg)
            low_msg = last_msg.lower()
            if decision is False or any(w in low_msg for w in ["no tengo", "no cuento", "crear", "registrar"]):
                pdata["has_llave_mx"] = False
                return {
                    "reply": (
                        "Para tramitar tu Acta de Nacimiento en línea necesitas una Cuenta Llave MX. "
                        "¿Te gustaría que te ayude a crearla en este momento? Indícame si deseas crearla o no."
                    ),
                    "detected_intent": "acta_nacimiento",
                    "required_data": ["confirm_create_llave"],
                    "is_fallback": is_offline,
                    "sources": ["llave.gob.mx"],
                }
            if decision is True or any(w in low_msg for w in ["si tengo", "sí tengo", "ya tengo", "ya cuento", "tengo llave", "cuento con"]):
                pdata["has_llave_mx"] = True
                return {
                    "reply": (
                        "Excelente. Para continuar con tu Acta de Nacimiento, por favor indícame tu usuario de Llave MX, "
                        "que es tu número de celular o tu correo electrónico. Tus datos no se quedan guardados."
                    ),
                    "detected_intent": "acta_nacimiento",
                    "required_data": ["llave_usuario", "llave_password"],
                    "is_fallback": is_offline,
                    "sources": ["llave.gob.mx"],
                }
            return {
                "reply": "Eso no corresponde a lo que te pregunté. ¿Ya cuentas con una Cuenta Llave MX para tramitar tu Acta de Nacimiento? Indícame si cuentas con una o no.",
                "detected_intent": "acta_nacimiento",
                "required_data": ["has_llave_mx"],
                "is_fallback": is_offline,
                "sources": ["llave.gob.mx"],
            }

        if pdata.get("has_llave_mx") is False:
            decision = evaluate_confirmation(last_msg)
            if decision is True:
                state.status = "idle"
                state.procedure_data = {}
                return {
                    "reply": (
                        "Perfecto, vamos a crear tu Cuenta Llave MX. "
                        "Abriendo el portal oficial para dar clic en Crear cuenta y regresar aquí a pedirte tu CURP."
                    ),
                    "detected_intent": "llave_mx",
                    "required_data": [],
                    "is_fallback": is_offline,
                    "sources": ["llave.gob.mx"],
                    "action": "execute_rpa",
                    "rpa_endpoint": "/rpa/llave-mx/iniciar",
                    "rpa_payload": {"session_id": session_id},
                }
            if decision is False:
                state.status = "idle"
                state.procedure_data = {}
                return {
                    "reply": "De acuerdo. Cuando gustes podemos intentar otro trámite (CURP, Semanas IMSS o Pasaporte). ¿En qué te puedo ayudar?",
                    "detected_intent": None,
                    "required_data": [],
                    "is_fallback": is_offline,
                    "sources": ["GovAssist Core Engine"],
                }
            return {
                "reply": "Eso no corresponde a lo que te pregunté. ¿Deseas que te ayude a crear tu Cuenta Llave MX ahora? Indícame si deseas continuar o no.",
                "detected_intent": "acta_nacimiento",
                "required_data": ["confirm_create_llave"],
                "is_fallback": is_offline,
                "sources": ["llave.gob.mx"],
            }

        # Paso 2: Recibir y confirmar usuario (número de celular o correo)
        if not pdata.get("llave_usuario"):
            email_match = re.search(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", spelled_email)
            tel_match = re.search(r"\b\d{10}\b", digits_compact) or re.search(r"\b\d{10}\b", spelled_alnum)
            if email_match:
                pdata["llave_usuario"] = email_match.group(0)
            elif tel_match:
                pdata["llave_usuario"] = tel_match.group(0)

            if pdata.get("llave_usuario"):
                pdata["llave_usuario_confirmed"] = False
                return {
                    "reply": (
                        f"Capturé tu correo o celular como: {pdata['llave_usuario']}. "
                        "¿Es correcto? Indícame si es correcto o si deseas corregirlo."
                    ),
                    "detected_intent": "acta_nacimiento",
                    "required_data": ["confirm_llave_usuario"],
                    "is_fallback": is_offline,
                    "sources": ["llave.gob.mx"],
                }
            # Si viene de corregir un correo previo y solo dictó la parte local sin @dominio
            if pdata.get("last_email_domain") and "@" not in last_msg:
                local_candidate = re.sub(r"[^a-zA-Z0-9_+-]", "", spelled_alnum.lower())
                if len(local_candidate) >= 3:
                    pdata["llave_usuario"] = f"{local_candidate}@{pdata['last_email_domain']}"
                    pdata["llave_usuario_confirmed"] = False
                    return {
                        "reply": (
                            f"Capturé tu correo como: {pdata['llave_usuario']}. "
                            "¿Es correcto? Indícame si es correcto o si deseas corregirlo."
                        ),
                        "detected_intent": "acta_nacimiento",
                        "required_data": ["confirm_llave_usuario"],
                        "is_fallback": is_offline,
                        "sources": ["llave.gob.mx"],
                    }
            return {
                "reply": "Eso no corresponde a un correo o número de celular válido. Por favor dime tu número de celular a 10 dígitos o tu correo electrónico. Si lo necesitas, puedes deletrearlo o escribirlo.",
                "detected_intent": "acta_nacimiento",
                "required_data": ["llave_usuario"],
                "is_fallback": is_offline,
                "sources": ["llave.gob.mx"],
            }

        if not pdata.get("llave_usuario_confirmed"):
            decision = evaluate_confirmation(last_msg)
            if decision is True:
                pdata["llave_usuario_confirmed"] = True
                return {
                    "reply": (
                        f"Perfecto, usuario confirmado: {pdata['llave_usuario']}. "
                        "Ahora, por favor escribe o dicta únicamente tu contraseña de Llave MX, "
                        "sin agregar palabras como 'mi contraseña es'. Esta información solo se usa en este momento y no se almacena."
                    ),
                    "detected_intent": "acta_nacimiento",
                    "required_data": ["llave_password"],
                    "is_fallback": is_offline,
                    "sources": ["llave.gob.mx"],
                }
            if decision is False:
                prev_usr = str(pdata.get("llave_usuario", ""))
                domain_hint = ""
                if "@" in prev_usr:
                    pdata["last_email_domain"] = prev_usr.split("@", 1)[1]
                    domain_hint = f" Si @{pdata['last_email_domain']} estaba bien, solo deletrea lo que va antes de la arroba (por ejemplo: 'r de ratón, a de árbol...')."
                pdata.pop("llave_usuario", None)
                pdata.pop("llave_usuario_confirmed", None)
                return {
                    "reply": (
                        f"De acuerdo, vamos a corregirlo.{domain_hint} "
                        "También puedes escribir tu correo completo en el teclado si lo prefieres."
                    ),
                    "detected_intent": "acta_nacimiento",
                    "required_data": ["llave_usuario"],
                    "is_fallback": is_offline,
                    "sources": ["llave.gob.mx"],
                }
            # Si en lugar de Sí/No envió directamente el correo o teléfono corregido
            email_retry = re.search(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", spelled_email)
            tel_retry = re.search(r"\b\d{10}\b", digits_compact) or re.search(r"\b\d{10}\b", spelled_alnum)
            if email_retry or tel_retry:
                pdata["llave_usuario"] = email_retry.group(0) if email_retry else tel_retry.group(0)
                return {
                    "reply": (
                        f"Actualicé tu correo o celular a: {pdata['llave_usuario']}. "
                        "¿Es correcto ahora? Indícame si es correcto o si no."
                    ),
                    "detected_intent": "acta_nacimiento",
                    "required_data": ["confirm_llave_usuario"],
                    "is_fallback": is_offline,
                    "sources": ["llave.gob.mx"],
                }
            return {
                "reply": f"Eso no corresponde a una confirmación. ¿Confirmas que tu usuario es {pdata['llave_usuario']}? Indícame si es correcto o no.",
                "detected_intent": "acta_nacimiento",
                "required_data": ["confirm_llave_usuario"],
                "is_fallback": is_offline,
                "sources": ["llave.gob.mx"],
            }

        # Paso 3: Recibir y confirmar contraseña de Llave MX antes de abrir el portal
        if not pdata.get("llave_password"):
            low_msg = last_msg.lower()
            if any(w in low_msg for w in ["usuario", "correo", "celular", "teléfono", "telefono"]) and any(
                e in low_msg for e in ["incorrecto", "incorrecta", "mal", "error", "corregir", "cambiar", "no es", "equivocado"]
            ):
                pdata.pop("llave_usuario", None)
                pdata.pop("llave_usuario_confirmed", None)
                return {
                    "reply": "Disculpa, vamos a corregir tu usuario. Por favor dime o escribe nuevamente tu número de celular a 10 dígitos o tu correo electrónico de Llave MX.",
                    "detected_intent": "acta_nacimiento",
                    "required_data": ["llave_usuario"],
                    "is_fallback": is_offline,
                    "sources": ["llave.gob.mx"],
                }

            pwd_clean = _parse_acta_llave_password(last_msg)
            if len(pwd_clean) >= 4:
                pdata["llave_password"] = pwd_clean
                pdata["llave_password_confirmed"] = False
                return {
                    "reply": (
                        f"Capturé tu contraseña como: {pwd_clean}\n\n"
                        f"Por favor confirma: ¿son correctos tu usuario ({pdata['llave_usuario']}) "
                        f"y tu contraseña ({pwd_clean}) para iniciar sesión en Llave MX? Indícame si son correctos o si deseas corregir alguno."
                    ),
                    "detected_intent": "acta_nacimiento",
                    "required_data": ["confirm_llave_password"],
                    "is_fallback": is_offline,
                    "sources": ["llave.gob.mx"],
                }
            return {
                "reply": "Eso no corresponde a una contraseña válida. Por favor escribe o dicta tu contraseña de Llave MX para continuar.",
                "detected_intent": "acta_nacimiento",
                "required_data": ["llave_password"],
                "is_fallback": is_offline,
                "sources": ["llave.gob.mx"],
            }

        if not pdata.get("llave_password_confirmed"):
            low_msg = last_msg.lower()
            decision = evaluate_confirmation(last_msg)
            if decision is True:
                llave_usuario = pdata["llave_usuario"]
                llave_password = pdata["llave_password"]
                state.status = "idle"
                state.procedure_data = {}
                return {
                    "reply": (
                        "Datos confirmados. Estamos abriendo el portal de Llave MX para tu Acta de Nacimiento. "
                        "Cuando aparezca el verificador de seguridad, resuelve el captcha y al finalizar regresaremos aquí a GovAssist."
                    ),
                    "detected_intent": "acta_nacimiento",
                    "required_data": [],
                    "is_fallback": is_offline,
                    "sources": ["miregistrocivil.gob.mx", "llave.gob.mx"],
                    "action": "execute_rpa",
                    "rpa_endpoint": "/rpa/acta",
                    "rpa_payload": {
                        "llave_usuario": llave_usuario,
                        "llave_password": llave_password,
                        "session_id": session_id,
                    },
                }

            if any(w in low_msg for w in ["usuario", "correo", "celular", "teléfono", "telefono"]):
                email_inline = re.search(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", spelled_email)
                tel_inline = re.search(r"\b\d{10}\b", digits_compact) or re.search(r"\b\d{10}\b", spelled_alnum)
                if email_inline or tel_inline:
                    pdata["llave_usuario"] = email_inline.group(0) if email_inline else tel_inline.group(0)
                    pdata["llave_usuario_confirmed"] = False
                    return {
                        "reply": (
                            f"Actualicé tu usuario a: {pdata['llave_usuario']}. "
                            "¿Es correcto ahora? Indícame si es correcto o si no."
                        ),
                        "detected_intent": "acta_nacimiento",
                        "required_data": ["confirm_llave_usuario"],
                        "is_fallback": is_offline,
                        "sources": ["llave.gob.mx"],
                    }
                pdata.pop("llave_usuario", None)
                pdata.pop("llave_usuario_confirmed", None)
                pdata.pop("llave_password", None)
                pdata.pop("llave_password_confirmed", None)
                return {
                    "reply": (
                        "De acuerdo, vamos a corregir tu correo o celular. Por favor deletrea letra por letra "
                        "tu correo (puedes decir 'arroba' y 'punto') o tu celular a 10 dígitos."
                    ),
                    "detected_intent": "acta_nacimiento",
                    "required_data": ["llave_usuario"],
                    "is_fallback": is_offline,
                    "sources": ["llave.gob.mx"],
                }

            if decision is False or any(w in low_msg for w in ["contraseña", "contrasena", "clave", "password"]):
                m_pwd_inline = re.search(
                    r"(?:contrase[ñn]a|clave|password)\s+(?:es|ser[ií]a|por)\s+(.+)$",
                    last_msg,
                    re.IGNORECASE,
                )
                inline_candidate = m_pwd_inline.group(1).strip() if m_pwd_inline else ""
                is_error_phrase = bool(
                    re.search(
                        r"\b(?:incorrect[oa]|mal[oa]?|error|equivocad[oa]|err[oó]ne[oa]|no\s+es|no\b)",
                        inline_candidate,
                        re.IGNORECASE,
                    )
                )
                if m_pwd_inline and decision is not False and not is_error_phrase and len(inline_candidate) >= 4:
                    new_pwd = _parse_acta_llave_password(inline_candidate)
                    pdata["llave_password"] = new_pwd
                    pdata["llave_password_confirmed"] = False
                    return {
                        "reply": (
                            f"Actualicé tu contraseña a: {new_pwd}\n\n"
                            f"¿Confirmas que tu usuario ({pdata['llave_usuario']}) y contraseña ({new_pwd}) "
                            "son correctos? Indícame si son correctos o si deseas corregir alguno."
                        ),
                        "detected_intent": "acta_nacimiento",
                        "required_data": ["confirm_llave_password"],
                        "is_fallback": is_offline,
                        "sources": ["llave.gob.mx"],
                    }
                pdata.pop("llave_password", None)
                pdata.pop("llave_password_confirmed", None)
                return {
                    "reply": (
                        "De acuerdo, vamos a corregir tu contraseña. Por favor deletrea tu contraseña letra por letra "
                        "(si lleva mayúsculas, di primero la letra y después 'mayúscula', por ejemplo: 'c mayúscula') "
                        "o escríbela en el teclado."
                    ),
                    "detected_intent": "acta_nacimiento",
                    "required_data": ["llave_password"],
                    "is_fallback": is_offline,
                    "sources": ["llave.gob.mx"],
                }

            return {
                "reply": (
                    f"Eso no corresponde a una confirmación. ¿Confirmas que tu usuario ({pdata['llave_usuario']}) y tu contraseña ({pdata['llave_password']}) "
                    "son correctos? Indícame si son correctos o si deseas cambiar el correo o la contraseña."
                ),
                "detected_intent": "acta_nacimiento",
                "required_data": ["confirm_llave_password"],
                "is_fallback": is_offline,
                "sources": ["llave.gob.mx"],
            }

    if intent == "llave_mx":
        cp_match = re.search(r"\b\d{5}\b", digits_compact) or re.search(r"\b\d{5}\b", spelled_alnum) or re.search(r"\b\d{5}\b", last_msg)
        if cp_match and not pdata.get("codigo_postal"):
            pdata["codigo_postal"] = cp_match.group(0)
        email_match = re.search(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", spelled_email)
        if email_match:
            pdata["correo"] = email_match.group(0)
        tel_match = re.search(r"\b\d{10}\b", digits_compact) or re.search(r"\b\d{10}\b", spelled_alnum) or re.search(r"\b\d{10}\b", last_msg)
        if tel_match:
            pdata["telefono"] = tel_match.group(0)

        missing = [k for k in ("curp", "codigo_postal", "correo", "telefono") if not pdata.get(k)]
        if not missing:
            state.status = "idle"
            payload = {
                "curp": pdata["curp"],
                "codigo_postal": pdata["codigo_postal"],
                "correo": pdata["correo"],
                "telefono": pdata["telefono"],
                "session_id": session_id,
            }
            state.procedure_data = {}
            return {
                "reply": (
                    "Excelente, ya tengo tus datos para crear tu Cuenta Llave MX. "
                    "Estamos conectando con el portal oficial de gob.mx para preparar tu registro."
                ),
                "detected_intent": "llave_mx",
                "required_data": [],
                "is_fallback": is_offline,
                "sources": ["llave.gob.mx"],
                "action": "execute_rpa",
                "rpa_endpoint": "/rpa/llave-mx/crear",
                "rpa_payload": payload,
            }
        prompts_llave = {
            "curp": "tu CURP de 18 caracteres",
            "codigo_postal": "tu Código Postal de 5 dígitos",
            "correo": "tu correo electrónico personal",
            "telefono": "tu número de teléfono celular a 10 dígitos",
        }
        return {
            "reply": f"Para crear tu Cuenta Llave MX, por favor indícame {prompts_llave[missing[0]]}. Si algo no se escribió bien, puedes deletrearlo letra por letra.",
            "detected_intent": "llave_mx",
            "required_data": missing,
            "is_fallback": is_offline,
            "sources": ["llave.gob.mx"],
        }

    if intent == "semanas_imss":
        low_msg = last_msg.lower()
        no_nss_phrases = [
            "no tengo", "no conozco", "no lo conozco", "no sé", "no se",
            "no lo sé", "no lo se", "no recuerdo", "ayuda con nss",
            "ayuda con el nss", "sacar nss", "localizar nss", "obtener nss",
            "tramitar nss", "número de seguridad social", "numero de seguridad social"
        ]
        if any(p in low_msg for p in no_nss_phrases):
            state.intent = "nss"
            missing_nss = [k for k in ("curp", "correo") if not pdata.get(k)]
            if not missing_nss:
                state.status = "idle"
                payload = {
                    "curp": pdata["curp"],
                    "correo": pdata["correo"],
                    "session_id": session_id,
                }
                state.procedure_data = {}
                return {
                    "reply": f"¡Con gusto te ayudo primero con tu NSS! Ya tengo tu CURP y correo, así que estamos conectando con el portal oficial de gob.mx / IMSS para enviarlo a {payload['correo']}.",
                    "detected_intent": "nss",
                    "required_data": [],
                    "is_fallback": is_offline,
                    "sources": ["serviciosdigitales.imss.gob.mx"],
                    "action": "execute_rpa",
                    "rpa_endpoint": "/rpa/nss",
                    "rpa_payload": payload,
                }
            prompts_nss = {
                "curp": "tu CURP de 18 caracteres",
                "correo": "tu correo electrónico donde recibirás tu NSS",
            }
            return {
                "reply": f"¡No te preocupes! Te ayudo primero a localizar o tramitar tu Número de Seguridad Social (NSS). Por favor indícame {prompts_nss[missing_nss[0]]}.",
                "detected_intent": "nss",
                "required_data": missing_nss,
                "is_fallback": is_offline,
                "sources": ["serviciosdigitales.imss.gob.mx"],
            }

        is_camera_doc = last_msg.startswith("Datos extraídos de mi")
        if is_camera_doc:
            if pdata.get("curp"):
                pdata["imss_curp_confirmed"] = True
                pdata.pop("_confirming_imss_curp", None)
        nss_match = (
            re.search(r"\b\d{11}\b", digits_compact)
            or re.search(r"\b\d{11}\b", spelled_alnum)
            or re.search(r"\b\d{11}\b", last_msg)
        )
        if not nss_match and is_camera_doc:
            labeled_nss = re.search(r"nss\s*:\s*([\d\s-]{11,16})", last_msg, re.IGNORECASE)
            if labeled_nss:
                nss_digits = re.sub(r"\D", "", labeled_nss.group(1))
                if len(nss_digits) == 11:
                    pdata["nss"] = nss_digits
                    pdata["imss_nss_confirmed"] = True
                    pdata.pop("_confirming_imss_nss", None)
        elif nss_match:
            if pdata.get("_confirming_imss_nss") and nss_match.group(0) != pdata.get("nss"):
                pdata["nss"] = nss_match.group(0)
                return {
                    "reply": f"Actualicé tu NSS a: {pdata['nss']}. ¿Es correcto ahora? Indícame si es correcto o si deseas corregirlo.",
                    "detected_intent": "semanas_imss",
                    "required_data": ["confirm_imss_nss"],
                    "is_fallback": is_offline,
                    "sources": ["imss.gob.mx"],
                }
            if not pdata.get("nss"):
                pdata["nss"] = nss_match.group(0)
            if is_camera_doc:
                pdata["imss_nss_confirmed"] = True
                pdata.pop("_confirming_imss_nss", None)
        email_match = re.search(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", spelled_email)
        if email_match and not pdata.get("_confirming_imss_telefono"):
            if pdata.get("_confirming_imss_correo") and email_match.group(0) != pdata.get("correo"):
                pdata["correo"] = email_match.group(0)
                return {
                    "reply": f"Actualicé tu correo electrónico a: {pdata['correo']}. ¿Es correcto ahora? Indícame si es correcto o si deseas corregirlo.",
                    "detected_intent": "semanas_imss",
                    "required_data": ["confirm_imss_correo"],
                    "is_fallback": is_offline,
                    "sources": ["imss.gob.mx"],
                }
            if not pdata.get("correo"):
                pdata["correo"] = email_match.group(0)
        if not nss_match and not is_camera_doc and not pdata.get("_confirming_imss_correo"):
            phone_match = (
                re.search(r"\b\d{10}\b", digits_compact)
                or re.search(r"\b\d{10}\b", spelled_alnum)
                or re.search(r"\b\d{10}\b", last_msg)
            )
            if phone_match:
                if pdata.get("_confirming_imss_telefono") and phone_match.group(0) != pdata.get("telefono"):
                    pdata["telefono"] = phone_match.group(0)
                    return {
                        "reply": f"Actualicé tu número de teléfono celular a: {pdata['telefono']}. ¿Es correcto ahora? Indícame si es correcto o si deseas corregirlo.",
                        "detected_intent": "semanas_imss",
                        "required_data": ["confirm_imss_telefono"],
                        "is_fallback": is_offline,
                        "sources": ["imss.gob.mx"],
                    }
                if not pdata.get("telefono"):
                    pdata["telefono"] = phone_match.group(0)

        has_any_data_now = bool(
            pdata.get("curp") or pdata.get("nss") or pdata.get("correo") or pdata.get("telefono")
        )
        imss_stage = pdata.get("_imss_stage")

        if imss_stage == "awaiting_req_confirm" and not has_any_data_now:
            lacks_reqs = bool(
                re.search(
                    r"\b(no|ninguno|ninguna|no\s+los\s+tengo|no\s+tengo|no\s+cuento|me\s+falta|me\s+faltan|tampoco|aun\s+no|todavia\s+no|todav[ií]a\s+no)\b",
                    low_msg,
                )
            )
            if lacks_reqs:
                mentions_curp = "curp" in low_msg
                mentions_nss = bool(re.search(r"\b(nss|seguridad social|numero de seguro|número de seguro)\b", low_msg))
                mentions_both = bool(re.search(r"\b(los dos|ambos|los 2|ninguno|todos)\b", low_msg)) or (mentions_curp and mentions_nss)
                if mentions_nss and not mentions_curp and not mentions_both:
                    state.pending_followup_procedures = []
                    state.return_to_procedure = "semanas_imss"
                    state.intent = "nss"
                    state.procedure_data = {}
                    return {
                        "reply": (
                            "¡No te preocupes! Te ayudo primero con tu Número de Seguridad Social (NSS). "
                            "Dime tu CURP y tu correo electrónico, o di 'mostrar documento' si tienes algún documento con tu CURP a la mano. "
                            "Toma en cuenta que al mostrar el documento solo se tomará tu CURP y después tendrás que proporcionar tu correo electrónico."
                        ),
                        "detected_intent": "nss",
                        "required_data": ["curp", "correo"],
                        "is_fallback": is_offline,
                        "sources": ["serviciosdigitales.imss.gob.mx"],
                    }
                if mentions_curp and not mentions_nss and not mentions_both:
                    state.pending_followup_procedures = []
                    state.return_to_procedure = "semanas_imss"
                    state.status = "collecting_curp_method"
                    state.intent = "curp"
                    state.slots = CurpSlots()
                    state.procedure_data = {}
                    return {
                        "reply": (
                            "¡No te preocupes! Te ayudo primero con tu CURP. "
                            "Para consultar tu CURP tienes tres opciones: 1. Decirme tu clave CURP si ya la tienes. "
                            "2. Decir 'tengo mi INE' o 'mostrar documento' para usar la cámara. 3. Dar tus datos personales paso a paso. ¿Cuál opción prefieres?"
                        ),
                        "detected_intent": "curp",
                        "required_data": [],
                        "is_fallback": is_offline,
                        "sources": ["gob.mx/curp"],
                    }
                pdata["_imss_stage"] = "choosing_missing_help"
                return {
                    "reply": (
                        "No te preocupes, puedo ayudarte a obtener tu CURP y tu Número de Seguridad Social (NSS). "
                        "¿Con cuál te gustaría que te ayude primero: con tu CURP, con tu NSS, o necesitas ayuda con los dos?"
                    ),
                    "detected_intent": "semanas_imss",
                    "required_data": ["curp", "nss", "correo"],
                    "is_fallback": is_offline,
                    "sources": ["imss.gob.mx"],
                }

            pdata["_imss_stage"] = "choosing_input_method"
            return {
                "reply": (
                    "¡Perfecto! ¿Cómo prefieres ingresar tus datos? "
                    "Puedes decir 'mostrar documento' si tienes una constancia de semanas cotizadas anterior u otro documento donde aparezcan tu CURP y tu NSS "
                    "(recuerda que después de extraerlos igual te pediré tu correo electrónico y tu número celular), "
                    "o decir 'decir mis datos' para dármelos paso a paso."
                ),
                "detected_intent": "semanas_imss",
                "required_data": ["curp", "nss", "correo", "telefono"],
                "is_fallback": is_offline,
                "sources": ["imss.gob.mx"],
            }

        if imss_stage == "choosing_missing_help" and not has_any_data_now:
            wants_curp = "curp" in low_msg
            wants_nss = bool(re.search(r"\b(nss|seguridad social|numero de seguro|número de seguro|seguro)\b", low_msg))
            wants_both = bool(re.search(r"\b(los dos|ambos|los 2|dos)\b", low_msg)) or (wants_curp and wants_nss)
            if wants_both:
                nss_pos = low_msg.find("nss") if "nss" in low_msg else low_msg.find("seguridad")
                curp_pos = low_msg.find("curp")
                start_with_nss = (nss_pos != -1 and (curp_pos == -1 or nss_pos < curp_pos)) and bool(
                    re.search(r"\b(primero|empezar|inicio|iniciar)\b", low_msg)
                )
                if start_with_nss:
                    state.pending_followup_procedures = ["curp"]
                    state.return_to_procedure = "semanas_imss"
                    state.intent = "nss"
                    state.procedure_data = {}
                    return {
                        "reply": (
                            "¡Con gusto! Empezaremos por tu Número de Seguridad Social (NSS) y al terminar pasaremos automáticamente a tu CURP. "
                            "Para tu NSS, dime tu CURP y tu correo electrónico, o di 'mostrar documento' si tienes algún documento con tu CURP a la mano."
                        ),
                        "detected_intent": "nss",
                        "required_data": ["curp", "correo"],
                        "is_fallback": is_offline,
                        "sources": ["serviciosdigitales.imss.gob.mx"],
                    }
                state.pending_followup_procedures = ["nss"]
                state.return_to_procedure = "semanas_imss"
                state.status = "collecting_curp_method"
                state.intent = "curp"
                state.slots = CurpSlots()
                state.procedure_data = {}
                return {
                    "reply": (
                        "¡Con gusto! Empezaremos por tu CURP y al terminar pasaremos automáticamente a tu Número de Seguridad Social (NSS). "
                        "Para consultar tu CURP tienes tres opciones: 1. Decirme tu clave CURP si ya la tienes. "
                        "2. Decir 'tengo mi INE' o 'mostrar documento' para usar la cámara. 3. Dar tus datos personales paso a paso. ¿Cuál opción prefieres?"
                    ),
                    "detected_intent": "curp",
                    "required_data": [],
                    "is_fallback": is_offline,
                    "sources": ["gob.mx/curp"],
                }
            if wants_curp:
                state.pending_followup_procedures = []
                state.return_to_procedure = "semanas_imss"
                state.status = "collecting_curp_method"
                state.intent = "curp"
                state.slots = CurpSlots()
                state.procedure_data = {}
                return {
                    "reply": (
                        "¡Con gusto te ayudo con tu CURP! Al terminar volveremos a tus Semanas Cotizadas del IMSS. "
                        "Para consultar tu CURP tienes tres opciones: 1. Decirme tu clave CURP si ya la tienes. "
                        "2. Decir 'tengo mi INE' o 'mostrar documento' para usar la cámara. 3. Dar tus datos personales paso a paso. ¿Cuál opción prefieres?"
                    ),
                    "detected_intent": "curp",
                    "required_data": [],
                    "is_fallback": is_offline,
                    "sources": ["gob.mx/curp"],
                }
            if wants_nss:
                state.pending_followup_procedures = []
                state.return_to_procedure = "semanas_imss"
                state.intent = "nss"
                state.procedure_data = {}
                return {
                    "reply": (
                        "¡Con gusto te ayudo con tu Número de Seguridad Social (NSS)! Al terminar volveremos a tus Semanas Cotizadas del IMSS. "
                        "Dime tu CURP y tu correo electrónico, o di 'mostrar documento' si tienes algún documento con tu CURP a la mano. "
                        "Toma en cuenta que al mostrar el documento solo se tomará tu CURP y después tendrás que proporcionar tu correo electrónico."
                    ),
                    "detected_intent": "nss",
                    "required_data": ["curp", "correo"],
                    "is_fallback": is_offline,
                    "sources": ["serviciosdigitales.imss.gob.mx"],
                }
            return {
                "reply": "Por favor indícamelo: ¿necesitas ayuda para obtener tu CURP, tu NSS, o los dos?",
                "detected_intent": "semanas_imss",
                "required_data": ["curp", "nss", "correo"],
                "is_fallback": is_offline,
                "sources": ["imss.gob.mx"],
            }

        if imss_stage == "choosing_input_method" and not has_any_data_now:
            wants_dictate = bool(
                re.search(
                    r"\b(decir|decirlos|decirlo|dictar|dictarlos|datos|paso a paso|escribir|teclear|por voz|te los digo|te los dicto|los tengo)\b",
                    low_msg,
                )
            )
            if wants_dictate:
                pdata["_imss_stage"] = "collecting_data"
                pdata["_prompted_imss"] = "curp"
                return {
                    "reply": "Perfecto, lo haremos paso a paso. Por favor, indícame tu CURP de 18 caracteres.",
                    "detected_intent": "semanas_imss",
                    "required_data": ["curp", "nss", "correo"],
                    "is_fallback": is_offline,
                    "sources": ["imss.gob.mx"],
                }
            return {
                "reply": (
                    "Por favor indícame cómo prefieres ingresar tus datos: "
                    "di 'mostrar documento' para escanear un documento con tu CURP y NSS "
                    "(después te pediré tu correo), o di 'decir mis datos' para dármelos paso a paso."
                ),
                "detected_intent": "semanas_imss",
                "required_data": ["curp", "nss", "correo"],
                "is_fallback": is_offline,
                "sources": ["imss.gob.mx"],
            }

        if has_any_data_now or imss_stage in ("awaiting_req_confirm", "choosing_input_method"):
            pdata["_imss_stage"] = "collecting_data"

        # Confirmación de CURP en Semanas Cotizadas (cuando se ingresa paso a paso)
        if pdata.get("curp") and not pdata.get("imss_curp_confirmed"):
            if not pdata.get("_confirming_imss_curp"):
                pdata["_confirming_imss_curp"] = True
                return {
                    "reply": f"Capturé tu CURP como: {pdata['curp']}. ¿Es correcta? Indícame si es correcta o si deseas corregirla.",
                    "detected_intent": "semanas_imss",
                    "required_data": ["confirm_imss_curp"],
                    "is_fallback": is_offline,
                    "sources": ["imss.gob.mx"],
                }
            decision = evaluate_confirmation(last_msg)
            if decision is True:
                pdata["imss_curp_confirmed"] = True
                pdata.pop("_confirming_imss_curp", None)
            elif decision is False or any(w in low_msg for w in ["corregir", "cambiar", "mal", "error"]):
                pdata.pop("curp", None)
                pdata.pop("_confirming_imss_curp", None)
                pdata["_prompted_imss"] = "curp"
                return {
                    "reply": "De acuerdo, vamos a corregir tu CURP. Por favor vuelve a dictar o escribir tu CURP de 18 caracteres. Si algo no se escribió bien, puedes deletrearlo letra por letra.",
                    "detected_intent": "semanas_imss",
                    "required_data": ["curp"],
                    "is_fallback": is_offline,
                    "sources": ["imss.gob.mx"],
                }
            else:
                return {
                    "reply": f"Eso no corresponde a una confirmación. ¿Es correcta tu CURP ({pdata['curp']})? Indícame si es correcta o si deseas corregirla.",
                    "detected_intent": "semanas_imss",
                    "required_data": ["confirm_imss_curp"],
                    "is_fallback": is_offline,
                    "sources": ["imss.gob.mx"],
                }

        # Confirmación de NSS en Semanas Cotizadas (cuando se ingresa paso a paso)
        if pdata.get("nss") and not pdata.get("imss_nss_confirmed"):
            if not pdata.get("_confirming_imss_nss"):
                pdata["_confirming_imss_nss"] = True
                return {
                    "reply": f"Capturé tu Número de Seguridad Social (NSS) como: {pdata['nss']}. ¿Es correcto? Indícame si es correcto o si deseas corregirlo.",
                    "detected_intent": "semanas_imss",
                    "required_data": ["confirm_imss_nss"],
                    "is_fallback": is_offline,
                    "sources": ["imss.gob.mx"],
                }
            decision = evaluate_confirmation(last_msg)
            if decision is True:
                pdata["imss_nss_confirmed"] = True
                pdata.pop("_confirming_imss_nss", None)
            elif decision is False or any(w in low_msg for w in ["corregir", "cambiar", "mal", "error"]):
                pdata.pop("nss", None)
                pdata.pop("_confirming_imss_nss", None)
                pdata["_prompted_imss"] = "nss"
                return {
                    "reply": "De acuerdo, vamos a corregir tu NSS. Por favor vuelve a dictar o escribir los 11 dígitos de tu NSS. Si algo no se escribió bien, puedes deletrearlo dígito por dígito.",
                    "detected_intent": "semanas_imss",
                    "required_data": ["nss"],
                    "is_fallback": is_offline,
                    "sources": ["imss.gob.mx"],
                }
            else:
                return {
                    "reply": f"Eso no corresponde a una confirmación. ¿Es correcto tu NSS ({pdata['nss']})? Indícame si es correcto o si deseas corregirlo.",
                    "detected_intent": "semanas_imss",
                    "required_data": ["confirm_imss_nss"],
                    "is_fallback": is_offline,
                    "sources": ["imss.gob.mx"],
                }

        # Confirmación de correo electrónico en Semanas Cotizadas
        if pdata.get("correo") and not pdata.get("imss_correo_confirmed"):
            if not pdata.get("_confirming_imss_correo"):
                pdata["_confirming_imss_correo"] = True
                return {
                    "reply": f"Capturé tu correo electrónico como: {pdata['correo']}. ¿Es correcto? Indícame si es correcto o si deseas corregirlo.",
                    "detected_intent": "semanas_imss",
                    "required_data": ["confirm_imss_correo"],
                    "is_fallback": is_offline,
                    "sources": ["imss.gob.mx"],
                }
            decision = evaluate_confirmation(last_msg)
            if decision is True:
                pdata["imss_correo_confirmed"] = True
                pdata.pop("_confirming_imss_correo", None)
            elif decision is False or any(w in low_msg for w in ["corregir", "cambiar", "mal", "error"]):
                pdata.pop("correo", None)
                pdata.pop("_confirming_imss_correo", None)
                pdata["_prompted_imss"] = "correo"
                return {
                    "reply": "De acuerdo, vamos a corregir tu correo electrónico. Por favor vuelve a dictar o escribir tu correo. Si algo no se escribió bien, puedes deletrearlo letra por letra.",
                    "detected_intent": "semanas_imss",
                    "required_data": ["correo"],
                    "is_fallback": is_offline,
                    "sources": ["imss.gob.mx"],
                }
            else:
                return {
                    "reply": f"Eso no corresponde a una confirmación. ¿Es correcto tu correo electrónico ({pdata['correo']})? Indícame si es correcto o si deseas corregirlo.",
                    "detected_intent": "semanas_imss",
                    "required_data": ["confirm_imss_correo"],
                    "is_fallback": is_offline,
                    "sources": ["imss.gob.mx"],
                }

        # Confirmación de número de teléfono celular en Semanas Cotizadas
        if pdata.get("telefono") and not pdata.get("imss_telefono_confirmed"):
            if not pdata.get("_confirming_imss_telefono"):
                pdata["_confirming_imss_telefono"] = True
                return {
                    "reply": f"Capturé tu número de teléfono celular como: {pdata['telefono']}. ¿Es correcto? Indícame si es correcto o si deseas corregirlo.",
                    "detected_intent": "semanas_imss",
                    "required_data": ["confirm_imss_telefono"],
                    "is_fallback": is_offline,
                    "sources": ["imss.gob.mx"],
                }
            decision = evaluate_confirmation(last_msg)
            if decision is True:
                pdata["imss_telefono_confirmed"] = True
                pdata.pop("_confirming_imss_telefono", None)
            elif decision is False or any(w in low_msg for w in ["corregir", "cambiar", "mal", "error"]):
                pdata.pop("telefono", None)
                pdata.pop("_confirming_imss_telefono", None)
                pdata["_prompted_imss"] = "telefono"
                return {
                    "reply": "De acuerdo, vamos a corregir tu número de teléfono celular. Por favor vuelve a dictar o escribir los 10 dígitos de tu celular. Si algo no se escribió bien, puedes deletrearlo dígito por dígito.",
                    "detected_intent": "semanas_imss",
                    "required_data": ["telefono"],
                    "is_fallback": is_offline,
                    "sources": ["imss.gob.mx"],
                }
            else:
                return {
                    "reply": f"Eso no corresponde a una confirmación. ¿Es correcto tu número de teléfono celular ({pdata['telefono']})? Indícame si es correcto o si deseas corregirlo.",
                    "detected_intent": "semanas_imss",
                    "required_data": ["confirm_imss_telefono"],
                    "is_fallback": is_offline,
                    "sources": ["imss.gob.mx"],
                }

        missing = [k for k in ("curp", "nss", "correo", "telefono") if not pdata.get(k)]
        if not missing:
            state.status = "idle"
            payload = {
                "curp": pdata["curp"],
                "nss": pdata["nss"],
                "correo": pdata["correo"],
                "telefono": pdata["telefono"],
                "session_id": session_id,
            }
            state.procedure_data = {}
            return {
                "reply": f"¡Listo! Estamos conectando con el portal oficial de gob.mx / IMSS para solicitar tu constancia al correo {payload['correo']}.",
                "detected_intent": "semanas_imss",
                "required_data": [],
                "is_fallback": is_offline,
                "sources": ["imss.gob.mx"],
                "action": "execute_rpa",
                "rpa_endpoint": "/rpa/imss",
                "rpa_payload": payload,
            }
        prompts = {
            "curp": "tu CURP de 18 caracteres",
            "nss": "tu Número de Seguridad Social de 11 dígitos, o dime 'no sé mi NSS' para ayudarte a obtenerlo",
            "correo": "tu correo electrónico donde recibirás la constancia",
            "telefono": "tu número de teléfono celular registrado en el IMSS a 10 dígitos",
        }
        already_asked = (not is_camera_doc) and (pdata.get("_prompted_imss") == missing[0])
        pdata["_prompted_imss"] = missing[0]
        if is_camera_doc and pdata.get("curp") and pdata.get("nss") and missing[0] == "correo":
            return {
                "reply": "¡Listo! Ya tomé tu CURP y tu Número de Seguridad Social del documento. Ahora, por favor indícame tu correo electrónico donde recibirás tu constancia.",
                "detected_intent": "semanas_imss",
                "required_data": missing,
                "is_fallback": is_offline,
                "sources": ["imss.gob.mx"],
            }
        if is_camera_doc and (pdata.get("curp") or pdata.get("nss")):
            return {
                "reply": f"¡Perfecto! Ya tomé el dato detectado del documento. Para continuar, por favor indícame {prompts[missing[0]]}.",
                "detected_intent": "semanas_imss",
                "required_data": missing,
                "is_fallback": is_offline,
                "sources": ["imss.gob.mx"],
            }
        prefix = "Eso no corresponde a lo que te pedí. " if already_asked else "Gracias. "
        return {
            "reply": f"{prefix}Para continuar con tus Semanas Cotizadas del IMSS, por favor indícame {prompts[missing[0]]}.",
            "detected_intent": "semanas_imss",
            "required_data": missing,
            "is_fallback": is_offline,
            "sources": ["imss.gob.mx"],
        }

    if intent == "nss":
        # Si la CURP proviene de la cámara ("Datos extraídos de mi ..."), ya fue confirmada en el modal
        if last_msg.startswith("Datos extraídos de mi") and pdata.get("curp"):
            pdata["nss_curp_confirmed"] = True
            pdata.pop("_confirming_nss_curp", None)

        email_match = re.search(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", spelled_email)
        if email_match and not pdata.get("_confirming_nss_curp"):
            if pdata.get("_confirming_nss_correo") and email_match.group(0) != pdata.get("correo"):
                pdata["correo"] = email_match.group(0)
                return {
                    "reply": f"Actualicé tu correo electrónico a: {pdata['correo']}. ¿Es correcto ahora? Indícame si es correcto o si deseas corregirlo.",
                    "detected_intent": "nss",
                    "required_data": ["confirm_nss_correo"],
                    "is_fallback": is_offline,
                    "sources": ["serviciosdigitales.imss.gob.mx"],
                }
            if not pdata.get("correo"):
                pdata["correo"] = email_match.group(0)

        # Confirmación de CURP en NSS
        if pdata.get("curp") and not pdata.get("nss_curp_confirmed"):
            if not pdata.get("_confirming_nss_curp"):
                pdata["_confirming_nss_curp"] = True
                return {
                    "reply": f"Capturé tu CURP como: {pdata['curp']}. ¿Es correcta? Indícame si es correcta o si deseas corregirla.",
                    "detected_intent": "nss",
                    "required_data": ["confirm_nss_curp"],
                    "is_fallback": is_offline,
                    "sources": ["serviciosdigitales.imss.gob.mx"],
                }
            decision = evaluate_confirmation(last_msg)
            if decision is True:
                pdata["nss_curp_confirmed"] = True
                pdata.pop("_confirming_nss_curp", None)
            elif decision is False or any(w in last_msg.lower() for w in ["corregir", "cambiar", "mal", "error"]):
                pdata.pop("curp", None)
                pdata.pop("_confirming_nss_curp", None)
                pdata["_prompted_nss"] = "curp"
                return {
                    "reply": "De acuerdo, vamos a corregir tu CURP. Por favor vuelve a dictar, deletrear o escribir tu CURP de 18 caracteres.",
                    "detected_intent": "nss",
                    "required_data": ["curp"],
                    "is_fallback": is_offline,
                    "sources": ["serviciosdigitales.imss.gob.mx"],
                }
            else:
                return {
                    "reply": f"Eso no corresponde a una confirmación. ¿Es correcta tu CURP ({pdata['curp']})? Indícame si es correcta o si deseas corregirla.",
                    "detected_intent": "nss",
                    "required_data": ["confirm_nss_curp"],
                    "is_fallback": is_offline,
                    "sources": ["serviciosdigitales.imss.gob.mx"],
                }

        # Confirmación de correo electrónico en NSS
        if pdata.get("nss_curp_confirmed") and pdata.get("correo") and not pdata.get("nss_correo_confirmed"):
            if not pdata.get("_confirming_nss_correo"):
                pdata["_confirming_nss_correo"] = True
                return {
                    "reply": f"Capturé tu correo electrónico como: {pdata['correo']}. ¿Es correcto? Indícame si es correcto o si deseas corregirlo.",
                    "detected_intent": "nss",
                    "required_data": ["confirm_nss_correo"],
                    "is_fallback": is_offline,
                    "sources": ["serviciosdigitales.imss.gob.mx"],
                }
            decision = evaluate_confirmation(last_msg)
            if decision is True:
                pdata["nss_correo_confirmed"] = True
                pdata.pop("_confirming_nss_correo", None)
            elif decision is False or any(w in last_msg.lower() for w in ["corregir", "cambiar", "mal", "error"]):
                pdata.pop("correo", None)
                pdata.pop("_confirming_nss_correo", None)
                pdata["_prompted_nss"] = "correo"
                return {
                    "reply": "De acuerdo, vamos a corregir tu correo. Por favor dime o escribe nuevamente tu correo electrónico, o puedes deletrearlo letra por letra (diciendo 'arroba' y 'punto').",
                    "detected_intent": "nss",
                    "required_data": ["correo"],
                    "is_fallback": is_offline,
                    "sources": ["serviciosdigitales.imss.gob.mx"],
                }
            else:
                return {
                    "reply": f"Eso no corresponde a una confirmación. ¿Es correcto tu correo ({pdata['correo']})? Indícame si es correcto o si deseas corregirlo.",
                    "detected_intent": "nss",
                    "required_data": ["confirm_nss_correo"],
                    "is_fallback": is_offline,
                    "sources": ["serviciosdigitales.imss.gob.mx"],
                }

        missing = [k for k in ("curp", "correo") if not pdata.get(k)]
        if not missing and pdata.get("nss_curp_confirmed") and pdata.get("nss_correo_confirmed"):
            state.status = "idle"
            payload = {
                "curp": pdata["curp"],
                "correo": pdata["correo"],
                "session_id": session_id,
            }
            state.procedure_data = {}
            return {
                "reply": (
                    f"Perfecto. Estamos conectando con el portal oficial del IMSS para tramitar o localizar tu NSS y enviarlo a {payload['correo']}. "
                    "En la ventana que se abrirá ya prellenamos tu CURP y la confirmación de tu correo; solo escribe las letras de la imagen en la casilla del captcha y presiona Continuar."
                ),
                "detected_intent": "nss",
                "required_data": [],
                "is_fallback": is_offline,
                "sources": ["serviciosdigitales.imss.gob.mx"],
                "action": "execute_rpa",
                "rpa_endpoint": "/rpa/nss",
                "rpa_payload": payload,
            }
        prompts = {
            "curp": "tu CURP de 18 caracteres",
            "correo": "tu correo electrónico donde recibirás tu Número de Seguridad Social",
        }
        already_asked = pdata.get("_prompted_nss") == missing[0]
        pdata["_prompted_nss"] = missing[0]
        prefix = "Eso no corresponde a lo que te pedí. " if already_asked else ""
        return {
            "reply": f"{prefix}Para tramitar o localizar tu Número de Seguridad Social, por favor indícame {prompts[missing[0]]}.",
            "detected_intent": "nss",
            "required_data": missing,
            "is_fallback": is_offline,
            "sources": ["serviciosdigitales.imss.gob.mx"],
        }

    if intent == "pasaporte":
        low = last_msg.lower()
        vig_match = re.search(r"\b(3|6|10)\b", last_msg)
        if vig_match:
            pdata["vigencia_anios"] = int(vig_match.group(1))
        elif re.search(r"\btres\b", low):
            pdata["vigencia_anios"] = 3
        elif re.search(r"\bseis\b", low):
            pdata["vigencia_anios"] = 6
        elif re.search(r"\bdiez\b", low):
            pdata["vigencia_anios"] = 10

        plain_inapam = re.sub(r"[.,!¡?¿\s]+", "", low)
        if any(w in low for w in ["inapam", "adulto mayor", "tercera edad", "descuento", "credencial"]) and not any(w in low for w in ["no tengo", "sin inapam", "no cuento"]):
            pdata["es_inapam"] = True
        elif plain_inapam in ("si", "sí") or "sí tengo" in low or "si tengo" in low:
            pdata["es_inapam"] = True
        elif any(w in low for w in ["no tengo", "sin descuento", "estandar", "estándar", "normal"]) or plain_inapam == "no":
            pdata["es_inapam"] = False

        if pdata.get("vigencia_anios"):
            es_inapam = bool(pdata.get("es_inapam", False))
            vigencia = int(pdata["vigencia_anios"])
            state.status = "idle"
            payload = {
                "curp": pdata.get("curp", "XXXX000000HXXXXXX0"),
                "vigencia_anios": vigencia,
                "es_inapam": es_inapam,
                "session_id": session_id,
            }
            state.procedure_data = {}
            return {
                "reply": f"Perfecto. Calculando derechos oficiales de Pasaporte SRE ({vigencia} años). Estamos conectando con el portal oficial de gob.mx.",
                "detected_intent": "pasaporte",
                "required_data": [],
                "is_fallback": is_offline,
                "sources": ["sre.gob.mx"],
                "action": "execute_rpa",
                "rpa_endpoint": "/rpa/pasaporte",
                "rpa_payload": payload,
            }
        already_asked = pdata.get("_prompted_pasaporte") is True
        pdata["_prompted_pasaporte"] = True
        prefix = "Eso no corresponde a la vigencia del pasaporte. " if already_asked else ""
        return {
            "reply": f"{prefix}Indícame qué vigencia de pasaporte deseas calcular (3, 6 o 10 años) y si cuentas con credencial INAPAM.",
            "detected_intent": "pasaporte",
            "required_data": ["vigencia_anios"],
            "is_fallback": is_offline,
            "sources": ["sre.gob.mx"],
        }

    # Deshabilitado momentáneamente por enfoque poblacional
    if any(k in msg_lower for k in ["cédula profesional", "cedula profesional", "cédula sep", "cedula sep"]):
        state.status = "idle"
        return {
            "reply": (
                "Por el momento el trámite de Cédula Profesional se encuentra deshabilitado temporalmente. "
                "Puedo ayudarte con: CURP, Acta de Nacimiento, Semanas Cotizadas del IMSS o Pasaporte. "
                "¿En cuál de estos te gustaría que te ayude?"
            ),
            "detected_intent": None,
            "required_data": [],
            "is_fallback": True,
            "sources": ["GovAssist Core Engine"],
        }

    state.status = "idle"
    return {
        "reply": "¿En qué trámite federal te puedo ayudar hoy (CURP, Acta, IMSS, Pasaporte)?",
        "detected_intent": None,
        "required_data": [],
        "is_fallback": is_offline,
        "sources": ["GovAssist Core Engine"],
    }


def _run_curp_fsm(state: SessionState, last_msg: str, api_key: str) -> str:
    """Ejecuta las transiciones de la máquina de estados para captura y validación de CURP."""
    # 3. FASE DE CORRECCIÓN SELECTIVA: RECEPCIÓN DEL VALOR CORREGIDO
    if state.status == "correcting_slot":
        field = state.correcting_field
        success = False
        if field == "nombres":
            c_val = clean_given_names(last_msg)
            if c_val:
                state.slots.nombres = c_val
                success = True
            else:
                return "No logré entender el deletreo. Por favor, deletrea tu nombre letra por letra (por ejemplo: 'jota u a ene' o 'j de jaime, u de uva...')."
        elif field == "primer_apellido":
            c_val = clean_paterno(last_msg)
            if c_val:
                state.slots.primer_apellido = c_val
                success = True
            else:
                return "No logré entender el deletreo. Por favor, deletrea tu primer apellido letra por letra (si es compuesto, di 'espacio' entre palabras)."
        elif field == "segundo_apellido":
            c_val, has_no = clean_materno(last_msg)
            if has_no:
                state.slots.segundo_apellido = "No tiene"
                success = True
            elif c_val:
                state.slots.segundo_apellido = c_val
                success = True
            else:
                return "No logré entender el deletreo. Por favor, deletrea tu segundo apellido letra por letra, o dime 'no tengo' si no cuentas con él."
        elif field == "fecha":
            c_val = clean_birth_date(last_msg)
            if c_val:
                state.slots.fecha = c_val
                success = True
            else:
                return "No logré reconocer la fecha. Por favor indícala indicando día, mes y año (por ejemplo: 17 de abril de 2001 o 17/04/2001)."
        elif field == "estado":
            c_val = clean_mexico_state(last_msg)
            if c_val:
                state.slots.estado = c_val
                success = True
            else:
                return "No reconocí la entidad. Por favor indícame tu estado de nacimiento (por ejemplo: Hidalgo, Tlaxcala, Puebla o CDMX)."
        elif field == "genero":
            c_val = clean_gender(last_msg)
            if c_val:
                state.slots.genero = c_val
                success = True
            else:
                return "Por favor, indícame tu género (hombre, mujer o no binario)."

        if success:
            state.status = "confirming"
            state.correcting_field = None
            return (
                "¡Dato actualizado con éxito!\n\n"
                "Por favor, verifica detenidamente si ahora todos tus datos son correctos:\n"
                f"{format_summary(state.slots)}\n\n"
                "¿Confirmas que esta información es correcta para proceder? Indícame si es correcta o si deseas corregir algún dato."
            )

    # 4. FASE DE CORRECCIÓN SELECTIVA: IDENTIFICACIÓN DEL CAMPO ERRÓNEO
    if state.status == "asking_correction_slot":
        target_field = detect_field_to_correct(last_msg)

        if target_field == "todo":
            state.status = "collecting"
            state.slots = CurpSlots()
            state.last_prompted_slot = "nombres"
            return "Entendido. Vamos a reiniciar todos tus datos desde el principio. Por favor, dime tu nombre o nombres de pila (sin apellidos)."

        if target_field == "ambiguous_apellido":
            return "¿Deseas corregir tu primer apellido (paterno) o tu segundo apellido (materno)?"

        if target_field:
            inline_val = extract_inline_correction(target_field, last_msg)
            if inline_val:
                setattr(state.slots, target_field, inline_val)
                state.status = "confirming"
                state.correcting_field = None
                return (
                    "¡Dato actualizado con éxito!\n\n"
                    "Por favor, verifica detenidamente si ahora todos tus datos son correctos:\n"
                    f"{format_summary(state.slots)}\n\n"
                    "¿Confirmas que esta información es correcta para proceder? Indícame si es correcta o si deseas corregir algún dato."
                )
            else:
                state.status = "correcting_slot"
                state.correcting_field = target_field
                prompts = {
                    "nombres": "deletreando letra por letra tu nombre o nombres de pila correctos (si tienes dos nombres di 'espacio' entre ellos; para mayúsculas di primero la letra y luego 'mayúscula', por ejemplo 'r mayúscula')",
                    "primer_apellido": "deletreando letra por letra tu primer apellido (apellido paterno) correcto (si es compuesto, di 'espacio' entre palabras; para mayúsculas di primero la letra y luego 'mayúscula')",
                    "segundo_apellido": "deletreando letra por letra tu segundo apellido (apellido materno) correcto (para mayúsculas di primero la letra y luego 'mayúscula'), o dime 'no tengo' si no cuentas con él",
                    "fecha": "tu fecha de nacimiento exacta (ej. 17 de abril de 2001 o 17/04/2001)",
                    "estado": "en qué estado de la República naciste",
                    "genero": "tu género (hombre, mujer o no binario)"
                }
                if target_field in ("nombres", "primer_apellido", "segundo_apellido"):
                    return f"De acuerdo. Por favor, corrígelo {prompts[target_field]}."
                return f"De acuerdo. Por favor, indícame {prompts[target_field]}."
        else:
            date_cand = clean_birth_date(last_msg)
            if date_cand:
                state.slots.fecha = date_cand
                state.status = "confirming"
                return f"¡Dato actualizado con éxito!\n\nPor favor, verifica detenidamente si ahora todos tus datos son correctos:\n{format_summary(state.slots)}\n\n¿Confirmas que esta información es correcta para proceder? (Responde Sí o No)"

            state_cand = clean_mexico_state(last_msg)
            if state_cand:
                state.slots.estado = state_cand
                state.status = "confirming"
                return f"¡Dato actualizado con éxito!\n\nPor favor, verifica detenidamente si ahora todos tus datos son correctos:\n{format_summary(state.slots)}\n\n¿Confirmas que esta información es correcta para proceder? (Responde Sí o No)"

            gender_cand = clean_gender(last_msg)
            if gender_cand:
                state.slots.genero = gender_cand
                state.status = "confirming"
                return f"¡Dato actualizado con éxito!\n\nPor favor, verifica detenidamente si ahora todos tus datos son correctos:\n{format_summary(state.slots)}\n\n¿Confirmas que esta información es correcta para proceder? (Responde Sí o No)"

            return "No logré identificar qué dato deseas corregir. Por favor, indícame el nombre del campo que quieres cambiar: nombre, apellido paterno, apellido materno, fecha, estado o género."

    # 5. FASE DE CONFIRMACIÓN (HITL)
    if state.status == "confirming":
        decision = evaluate_confirmation(last_msg)

        if decision is False:
            target_field = detect_field_to_correct(last_msg)
            if target_field == "todo":
                state.status = "collecting"
                state.slots = CurpSlots()
                state.last_prompted_slot = "nombres"
                return "Entendido. Vamos a reiniciar todos tus datos desde el principio. Por favor, dime tu nombre o nombres de pila (sin apellidos)."
            elif target_field == "ambiguous_apellido":
                state.status = "asking_correction_slot"
                return "¿Deseas corregir tu primer apellido (paterno) o tu segundo apellido (materno)?"
            elif target_field:
                inline_val = extract_inline_correction(target_field, last_msg)
                if inline_val:
                    setattr(state.slots, target_field, inline_val)
                    return (
                        "¡Dato actualizado con éxito!\n\n"
                        "Por favor, verifica detenidamente si ahora todos tus datos son correctos:\n"
                        f"{format_summary(state.slots)}\n\n"
                        "¿Confirmas que esta información es correcta para proceder? Indícame si es correcta o si deseas corregir algún dato."
                    )
                else:
                    state.status = "correcting_slot"
                    state.correcting_field = target_field
                    prompts = {
                        "nombres": "tu nombre o nombres de pila (sin apellidos) correcto",
                        "primer_apellido": "tu primer apellido (apellido paterno) correcto",
                        "segundo_apellido": "tu segundo apellido (apellido materno) correcto (o dime 'no tengo' si no cuentas con él)",
                        "fecha": "tu fecha de nacimiento exacta (ej. 17 de abril de 2001)",
                        "estado": "en qué estado de la República naciste",
                        "genero": "tu género (hombre o mujer)"
                    }
                    return f"De acuerdo. Por favor, indícame {prompts[target_field]}."
            else:
                state.status = "asking_correction_slot"
                return "Entendido. No te preocupes, vamos a corregirlo. ¿En qué dato está el error? (Puedes decirme: nombre, apellido paterno, apellido materno, fecha, estado o género)."

        elif decision is True:
            state.status = "confirmed"
            summary = (
                "¡Datos confirmados exitosamente!\n\n"
                f"• Nombres: {state.slots.nombres}\n"
                f"• Primer Apellido: {state.slots.primer_apellido}\n"
                f"• Segundo Apellido: {state.slots.segundo_apellido or 'N/A'}\n"
                f"• Fecha de Nacimiento: {state.slots.fecha}\n"
                f"• Estado: {state.slots.estado}\n"
                f"• Género: {state.slots.genero}\n\n"
                "Estamos conectando con el portal oficial de gob.mx para realizar tu consulta. "
                "Cuando se abra la ventana del portal, primero haz clic en la casilla del captcha ('No soy un robot') y resuelve las imágenes si aparecen, y después presiona el botón 'Buscar'."
            )
            return summary
        else:
            return "Necesito tu confirmación para continuar. ¿Son correctos los datos que ves en pantalla? Indícame si son correctos o si deseas corregir alguno."

    # 6. EXTRACCIÓN HEURÍSTICA Y NER EN FASE DE RECOLECCIÓN
    if state.status == "collecting":
        last_slot = state.last_prompted_slot
        slot_updated = False

        if last_slot == "nombres" and not state.slots.nombres:
            c_nom = clean_given_names(last_msg)
            if c_nom:
                state.slots.nombres = c_nom
                slot_updated = True
            else:
                return "Eso no corresponde a tu nombre de pila. Por favor, dime únicamente tu nombre o nombres (sin apellidos)."
        elif last_slot == "primer_apellido" and not state.slots.primer_apellido:
            c_pat = clean_paterno(last_msg)
            if c_pat:
                state.slots.primer_apellido = c_pat
                slot_updated = True
            else:
                return "Eso no corresponde a tu primer apellido. Por favor, dime únicamente tu apellido paterno."
        elif last_slot == "segundo_apellido" and not state.slots.segundo_apellido:
            c_mat, has_no = clean_materno(last_msg)
            state.slots.segundo_apellido = "No tiene" if has_no else c_mat
            if state.slots.segundo_apellido:
                slot_updated = True
            else:
                return "Eso no corresponde a tu segundo apellido. Por favor, dime únicamente tu apellido materno, o di 'no tengo' si no cuentas con él."
        elif last_slot == "fecha" and not state.slots.fecha:
            c_fec = clean_birth_date(last_msg)
            if c_fec:
                state.slots.fecha = c_fec
                slot_updated = True
            else:
                return "Eso no corresponde a tu fecha de nacimiento. Por favor indícala con día, mes y año (por ejemplo: 17 de abril de 2001 o 17/04/2001)."
        elif last_slot == "estado" and not state.slots.estado:
            c_est = clean_mexico_state(last_msg)
            if c_est:
                state.slots.estado = c_est
                slot_updated = True
            else:
                return "Eso no corresponde a un estado de la República. Por favor indícame tu estado de nacimiento (por ejemplo: Hidalgo, Tlaxcala, Puebla o CDMX)."
        elif last_slot == "genero" and not state.slots.genero:
            c_gen = clean_gender(last_msg)
            if c_gen:
                state.slots.genero = c_gen
                slot_updated = True
            else:
                return "Eso no corresponde a tu género. Por favor, indícame únicamente: hombre, mujer o no binario."

        if not slot_updated and api_key and "invalid" not in api_key.lower():
            try:
                client = Groq(api_key=api_key)
                extractor_prompt = (
                    "Eres un extractor NER para trámites oficiales de México. Analiza el texto e ignora la paja conversacional. "
                    "Devuelve ÚNICAMENTE un JSON con las claves: 'nombres', 'primer_apellido', 'segundo_apellido', 'fecha', 'estado', 'genero'. "
                    "Si un dato no existe, asigna null. No agregues texto adicional."
                )
                extract_res = client.chat.completions.create(
                    model=os.getenv("GROQ_LLM_MODEL", "llama-3.3-70b-versatile"),
                    messages=[
                        {"role": "system", "content": extractor_prompt},
                        {"role": "user", "content": last_msg}
                    ],
                    response_format={"type": "json_object"},
                    temperature=0.0
                )
                extracted = json.loads(extract_res.choices[0].message.content)

                if not state.slots.nombres and extracted.get("nombres"):
                    clean_n = clean_given_names(str(extracted["nombres"]))
                    if clean_n: state.slots.nombres = clean_n

                if not state.slots.primer_apellido and extracted.get("primer_apellido"):
                    clean_p = clean_paterno(str(extracted["primer_apellido"]))
                    if clean_p: state.slots.primer_apellido = clean_p

                if not state.slots.segundo_apellido and extracted.get("segundo_apellido"):
                    clean_m, _ = clean_materno(str(extracted["segundo_apellido"]))
                    if clean_m: state.slots.segundo_apellido = clean_m

                if not state.slots.fecha and extracted.get("fecha"):
                    clean_f = clean_birth_date(str(extracted["fecha"]))
                    if clean_f: state.slots.fecha = clean_f

                if not state.slots.estado and extracted.get("estado"):
                    clean_e = clean_mexico_state(str(extracted["estado"]))
                    if clean_e: state.slots.estado = clean_e

                if not state.slots.genero and extracted.get("genero"):
                    clean_g = clean_gender(str(extracted["genero"]))
                    if clean_g: state.slots.genero = clean_g
            except Exception as e:
                logger.error(f"Error NER JSON Groq: {str(e)}")

    # 7. DETERMINACIÓN DEL SIGUIENTE SLOT SECUENCIAL
    missing_slot = None
    missing_prompt = ""
    if not state.slots.nombres:
        missing_slot = "nombres"
        missing_prompt = "tu nombre o nombres de pila, sin apellidos"
    elif not state.slots.primer_apellido:
        missing_slot = "primer_apellido"
        missing_prompt = "tu primer apellido o apellido paterno"
    elif not state.slots.segundo_apellido:
        missing_slot = "segundo_apellido"
        missing_prompt = "tu segundo apellido o apellido materno, o dime 'no tengo' si no cuentas con él"
    elif not state.slots.fecha:
        missing_slot = "fecha"
        missing_prompt = "tu fecha de nacimiento exacta, por ejemplo 17 de abril de 2001"
    elif not state.slots.estado:
        missing_slot = "estado"
        missing_prompt = "en qué estado de la República naciste"
    elif not state.slots.genero:
        missing_slot = "genero"
        missing_prompt = "tu género: hombre, mujer o no binario"

    # Transición al completar recolección
    if not missing_slot:
        state.status = "confirming"
        state.last_prompted_slot = None
        return (
            "¡Excelente! He extraído y separado todos tus datos de forma segura.\n\n"
            "Por favor, verifica detenidamente que sean correctos:\n"
            f"{format_summary(state.slots)}\n\n"
            "¿Confirmas que esta información es correcta para proceder? Indícame si es correcta o si deseas corregir algún dato."
        )

    state.last_prompted_slot = missing_slot

    prefix = ""
    if not state.greeted:
        state.greeted = True
    else:
        acks = ["Perfecto. ", "Muy bien. ", "Anotado. ", "Gracias. "]
        prefix = acks[len(last_msg) % len(acks)]

    return f"{prefix}Por favor, dime {missing_prompt}."


def get_groq_response(messages_history: list, session_id: str = "default_session") -> str:
    """Wrapper compatible hacia atrás que retorna únicamente el texto de respuesta."""
    return str(process_chat_turn(messages_history, session_id=session_id)["reply"])
