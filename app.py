#!/usr/bin/env python3
"""
Ari · The Kids Voice — sistema agéntico de contención, agenda y CRM.

Agentes (orquestados, con herramientas reales y guardarraíles duros):
  1. Ari Contención   — conversa, escucha, valida, no diagnostica ni vende.
  2. Triage/Seguridad — riesgo, diagnóstico, precio y Tutor Shadow.
  3. Agenda           — propone horarios reales, reserva, genera ICS y
                        crea el evento en Google Calendar si hay credenciales.
  4. Matching         — propone terapeutas por competencias; NUNCA asigna:
                        la aprobación final es humana (panel CRM).
  5. CRM/Ficha        — familia, niño, comuna, preocupación, línea de tiempo.
  6. Ads Intake       — atribución Meta (campaña/comuna) y métricas de embudo.
  7. Supervisor       — auditoría de cada acción, derivaciones y avisos al equipo.

Open source (MIT). ARQUITECTURA POR REGLAS: la IA (API de DeepSeek) es SOLO
interpretativa — entiende lenguaje natural y extrae intención/datos en JSON.
La IA NO redacta respuestas, NO decide, NO agenda, NO cotiza, NO diagnostica
y NO asigna terapeutas. Todo eso lo hace el motor de reglas determinista de
este código, auditable y testeable. Sin IA, el extractor por reglas sigue
funcionando igual.

Sin dependencias externas: Python 3.11+ y SQLite.
"""
import hashlib, hmac, json, os, re, sqlite3, threading, urllib.request, urllib.error
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

import integrations

ROOT = Path(__file__).resolve().parent
TZ = ZoneInfo(os.getenv("ARI_TIMEZONE", "America/Santiago"))
DB_PATH = os.getenv("ARI_DB", str(ROOT / "ari.db"))
CONFIG_PATH = os.getenv("ARI_CONFIG", str(ROOT / "config.json"))
LOCK = threading.Lock()

DEFAULT_CONFIG = {
    "centro": "The Kids Voice",
    "director": "Director del centro",
    "whatsapp_oficial": "+56 9 XXXX XXXX",
    "precio_evaluacion": {"ISAPRE": 44990, "FONASA": 34990},
    "horarios_asesoria": ["10:00", "12:00", "16:00", "18:00"],
    "dias_habiles": [0, 1, 2, 3, 4],          # lun..vie
    "duracion_min": 30,
    "comunas_cobertura": ["Las Condes", "Vitacura", "Lo Barnechea", "Providencia",
                          "Ñuñoa", "La Reina", "Peñalolén", "Macul", "Santiago",
                          "Huechuraba", "Colina", "Chicureo", "Maipú", "La Florida"],
    "equipo_aviso_whatsapp": [],              # números a avisar por cita nueva
}

def load_config():
    cfg = dict(DEFAULT_CONFIG)
    p = Path(CONFIG_PATH)
    if p.exists():
        cfg.update(json.loads(p.read_text(encoding="utf-8")))
    return cfg

CFG = load_config()

# ---------------------------------------------------------------- base de datos
SCHEMA = """
CREATE TABLE IF NOT EXISTS families(
  id INTEGER PRIMARY KEY, phone TEXT UNIQUE NOT NULL, adult_name TEXT,
  child_name TEXT, child_age INTEGER, comuna TEXT, concern TEXT,
  expectation TEXT, modality TEXT, stage TEXT DEFAULT 'new',
  source TEXT, campaign TEXT, state TEXT DEFAULT '{}',
  created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY, family_id INTEGER, direction TEXT, body TEXT,
  external_id TEXT UNIQUE, created_at TEXT);
CREATE TABLE IF NOT EXISTS appointments(
  id INTEGER PRIMARY KEY, family_id INTEGER, professional TEXT,
  starts_at TEXT, ends_at TEXT, status TEXT DEFAULT 'booked',
  calendar_status TEXT DEFAULT 'pending', ics TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS therapists(
  id INTEGER PRIMARY KEY, name TEXT, specialties TEXT, age_min INTEGER,
  age_max INTEGER, modalities TEXT, comunas TEXT, approach TEXT,
  experience_years INTEGER, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS matches(
  id INTEGER PRIMARY KEY, family_id INTEGER, therapist_id INTEGER,
  score INTEGER, reasons TEXT, status TEXT DEFAULT 'pending_human_approval',
  created_at TEXT, decided_at TEXT);
CREATE TABLE IF NOT EXISTS handoffs(
  id INTEGER PRIMARY KEY, family_id INTEGER, reason TEXT, detail TEXT,
  status TEXT DEFAULT 'open', created_at TEXT);
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY, family_id INTEGER, agent TEXT, action TEXT,
  detail TEXT, created_at TEXT);
"""

def db():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn

def now():
    return datetime.now(TZ).isoformat(timespec="seconds")

def audit(conn, family_id, agent, action, detail=""):
    conn.execute("INSERT INTO audit(family_id,agent,action,detail,created_at) VALUES(?,?,?,?,?)",
                 (family_id, agent, action, str(detail)[:500], now()))

# ---------------------------------------------------------------- herramientas
def tool_upsert_family(conn, phone, source=None, campaign=None):
    row = conn.execute("SELECT * FROM families WHERE phone=?", (phone,)).fetchone()
    if row:
        if source and not row["source"]:
            conn.execute("UPDATE families SET source=?,campaign=? WHERE id=?", (source, campaign, row["id"]))
        return dict(conn.execute("SELECT * FROM families WHERE id=?", (row["id"],)).fetchone())
    cur = conn.execute(
        "INSERT INTO families(phone,source,campaign,created_at,updated_at) VALUES(?,?,?,?,?)",
        (phone, source, campaign, now(), now()))
    audit(conn, cur.lastrowid, "crm", "crear_familia", phone)
    return dict(conn.execute("SELECT * FROM families WHERE id=?", (cur.lastrowid,)).fetchone())

def tool_update_family(conn, fam, fields):
    fields = {k: v for k, v in fields.items() if v not in (None, "")}
    if not fields:
        return fam
    sets = ",".join(f"{k}=?" for k in fields)
    conn.execute(f"UPDATE families SET {sets},updated_at=? WHERE id=?",
                 (*fields.values(), now(), fam["id"]))
    audit(conn, fam["id"], "crm", "actualizar_ficha", json.dumps(fields, ensure_ascii=False))
    return dict(conn.execute("SELECT * FROM families WHERE id=?", (fam["id"],)).fetchone())

def tool_handoff(conn, fam, reason, detail):
    cur = conn.execute("INSERT INTO handoffs(family_id,reason,detail,created_at) VALUES(?,?,?,?)",
                       (fam["id"], reason, detail[:500], now()))
    audit(conn, fam["id"], "supervisor", "derivar_humano", reason)
    integrations.chatwoot_handoff(fam, reason, detail)
    integrations.emit_event("derivacion.abierta", fam, {"reason": reason}, ref=str(cur.lastrowid))
    return cur.lastrowid

def available_slots(conn, count=3):
    """Horarios reales: días hábiles configurados, sin chocar con citas."""
    booked = {r["starts_at"] for r in conn.execute(
        "SELECT starts_at FROM appointments WHERE status='booked'")}
    slots, day = [], datetime.now(TZ).date() + timedelta(days=1)
    while len(slots) < count and (day - datetime.now(TZ).date()).days < 21:
        if day.weekday() in CFG["dias_habiles"]:
            for hhmm in CFG["horarios_asesoria"]:
                h, m = map(int, hhmm.split(":"))
                start = datetime(day.year, day.month, day.day, h, m, tzinfo=TZ)
                if start.isoformat(timespec="seconds") not in booked:
                    slots.append(start)
                    if len(slots) == count:
                        break
        day += timedelta(days=1)
    return slots

def make_ics(fam, start, end):
    uid = hashlib.sha256(f"{fam['phone']}{start.isoformat()}".encode()).hexdigest()[:16]
    fmt = lambda d: d.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Ari Kids Voice//ES\r\n"
            "BEGIN:VEVENT\r\n"
            f"UID:{uid}@thekidsvoice.cl\r\nDTSTAMP:{fmt(datetime.now(TZ))}\r\n"
            f"DTSTART:{fmt(start)}\r\nDTEND:{fmt(end)}\r\n"
            f"SUMMARY:Asesoría The Kids Voice — {fam.get('adult_name') or 'Familia'}"
            f" ({fam.get('child_name') or 'niño/a'})\r\n"
            f"DESCRIPTION:Preocupación: {fam.get('concern') or '-'} · Comuna: {fam.get('comuna') or '-'}"
            f" · WhatsApp: {fam['phone']}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")

def tool_book(conn, fam, start):
    end = start + timedelta(minutes=CFG["duracion_min"])
    clash = conn.execute("SELECT id FROM appointments WHERE starts_at=? AND status='booked'",
                         (start.isoformat(timespec="seconds"),)).fetchone()
    if clash:
        return None
    ics = make_ics(fam, start, end)
    cal_status = google_calendar_event(fam, start, end)  # 'created' o 'pending_credentials'
    cur = conn.execute(
        "INSERT INTO appointments(family_id,professional,starts_at,ends_at,calendar_status,ics,created_at)"
        " VALUES(?,?,?,?,?,?,?)",
        (fam["id"], CFG["director"], start.isoformat(timespec="seconds"),
         end.isoformat(timespec="seconds"), cal_status, ics, now()))
    audit(conn, fam["id"], "agenda", "reservar_asesoria", start.isoformat())
    notify_team(f"❤️ Nueva asesoría agendada por Ari\nFamilia: {fam.get('adult_name') or fam['phone']}"
                f"\nNiño/a: {fam.get('child_name') or '-'} ({fam.get('child_age') or '-'} años)"
                f"\nComuna: {fam.get('comuna') or '-'}\nCuándo: {fmt_slot(start)}"
                f"\nPreocupación: {fam.get('concern') or '-'}")
    audit(conn, fam["id"], "supervisor", "avisar_equipo", "cita nueva")
    return cur.lastrowid

def google_calendar_event(fam, start, end):
    """Crea el evento si el centro entrega credenciales; si no, queda ICS listo."""
    cal_id, token = os.getenv("GOOGLE_CALENDAR_ID"), os.getenv("GOOGLE_ACCESS_TOKEN")
    hook = os.getenv("GOOGLE_CALENDAR_WEBHOOK_URL")
    payload = {"summary": f"Asesoría The Kids Voice — {fam.get('adult_name') or 'Familia'}",
               "description": f"Niño/a: {fam.get('child_name')} · {fam.get('concern')} · {fam['phone']}",
               "start": {"dateTime": start.isoformat(), "timeZone": str(TZ)},
               "end": {"dateTime": end.isoformat(), "timeZone": str(TZ)}}
    try:
        if cal_id and token:
            req = urllib.request.Request(
                f"https://www.googleapis.com/calendar/v3/calendars/{cal_id}/events",
                data=json.dumps(payload).encode(), method="POST",
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=10).read()
            return "created"
        if hook:
            req = urllib.request.Request(hook, data=json.dumps(payload).encode(), method="POST",
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=10).read()
            return "created_via_webhook"
    except Exception:
        return "error"
    return "pending_credentials"

# ------------------------------------------------- matching por competencias
SPECIALTY_KEYWORDS = {
    "fonoaudiología": ["lenguaje", "habla", "hablar", "comunica", "pronuncia", "palabras", "tartamud"],
    "psicología infantil": ["conducta", "rabieta", "agresiv", "ansiedad", "miedo", "emocion", "pega", "llora"],
    "terapia ocupacional": ["motric", "sensorial", "coordinación", "coordinacion", "escribe", "equilibrio"],
    "psicopedagogía": ["colegio", "aprendizaje", "atención", "atencion", "concentra", "lectura", "tareas", "distrae"],
    "TEA": ["autismo", "tea", "asperger", "espectro"],
}

def needed_specialties(text):
    t = (text or "").lower()
    return [s for s, kws in SPECIALTY_KEYWORDS.items() if any(k in t for k in kws)]

def tool_propose_matches(conn, fam):
    """Propone por competencias. La asignación SIEMPRE la aprueba un humano."""
    needs = needed_specialties(fam.get("concern"))
    proposals = []
    for th in conn.execute("SELECT * FROM therapists WHERE active=1"):
        specs = json.loads(th["specialties"] or "[]")
        mods = json.loads(th["modalities"] or "[]")
        comunas = json.loads(th["comunas"] or "[]")
        score, reasons = 0, []
        hit = [s for s in needs if s in specs]
        if hit:
            score += 40 * len(hit); reasons.append("Especialidad: " + ", ".join(hit))
        age = fam.get("child_age")
        if age and th["age_min"] is not None and th["age_min"] <= age <= (th["age_max"] or 99):
            score += 20; reasons.append(f"Trabaja con niños de {age} años")
        if fam.get("modality") and fam["modality"] in mods:
            score += 15; reasons.append("Modalidad: " + fam["modality"])
        if fam.get("comuna") and fam["comuna"] in comunas:
            score += 15; reasons.append("Cobertura en " + fam["comuna"])
        if th["experience_years"]:
            score += min(th["experience_years"], 10); reasons.append(f"{th['experience_years']} años de experiencia")
        if score > 0:
            proposals.append((score, th["id"], "; ".join(reasons)))
    proposals.sort(reverse=True)
    created = []
    for score, tid, reasons in proposals[:3]:
        exists = conn.execute("SELECT id FROM matches WHERE family_id=? AND therapist_id=? AND status='pending_human_approval'",
                              (fam["id"], tid)).fetchone()
        if not exists:
            cur = conn.execute("INSERT INTO matches(family_id,therapist_id,score,reasons,created_at) VALUES(?,?,?,?,?)",
                               (fam["id"], tid, score, reasons, now()))
            created.append(cur.lastrowid)
    if created:
        audit(conn, fam["id"], "matching", "proponer_por_competencias",
              f"{len(created)} propuestas, aprobación humana pendiente")
    return created

# ---------------------------------------------------------------- avisos / WhatsApp
def evolution_send(phone, text):
    url, key, inst = (os.getenv("EVOLUTION_URL"), os.getenv("EVOLUTION_API_KEY"),
                      os.getenv("EVOLUTION_INSTANCE", "ari-kids-voice"))
    if not (url and key):
        return False
    try:
        req = urllib.request.Request(
            f"{url.rstrip('/')}/message/sendText/{inst}",
            data=json.dumps({"number": re.sub(r"\D", "", phone), "text": text}).encode(),
            method="POST", headers={"apikey": key, "Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10).read()
        return True
    except Exception:
        return False

def notify_team(text):
    sent = [evolution_send(n, text) for n in CFG.get("equipo_aviso_whatsapp", [])]
    return any(sent)

# ---------------------------------------------------------------- extracción
RISK_WORDS = ["se quiere morir", "quiere morir", "suicid", "se hace daño", "se golpea la cabeza",
              "emergencia", "urgente", "hospital", "convuls", "no respira", "maltrato", "abuso"]
DIAGNOSIS_WORDS = ["diagnóstico", "diagnostico", "diagnosticar", "¿tiene autismo", "tiene autismo?",
                   "qué trastorno", "que trastorno", "medicamento", "medicación", "receta"]
PRICE_WORDS = ["cuánto cuesta", "cuanto cuesta", "cuánto vale", "cuanto vale", "precio", "valor de",
               "tarifa", "cobran", "sale la"]
DECLINE_WORDS = ["no quiero llamada", "no puedo llamada", "sin llamada", "no quiero videollamada",
                 "no me llamen", "prefiero por aquí", "prefiero por aca", "solo el precio",
                 "solo dime el precio", "no quiero agendar"]

def extract(text, fam):
    t, low = text.strip(), text.lower()
    out = {}
    m = re.search(r"\b(\d{1,2})\s*años\b", low)
    if m and 1 <= int(m.group(1)) <= 18:
        out["child_age"] = int(m.group(1))
    m = re.search(r"(?i:se llama|mi hij[oa](?:\s+se llama)?|hij[oa],?)\s+([A-ZÁÉÍÓÚÑ][a-záéíóúñ]+)", t)
    if m and m.group(1).lower() not in ("tiene", "años", "es"):
        out["child_name"] = m.group(1)
    m = re.search(r"(?i:soy|me llamo|mi nombre es)\s+([A-ZÁÉÍÓÚÑ][a-záéíóúñ]+(?:\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+)?)", t)
    if m:
        out["adult_name"] = m.group(1)
    for comuna in CFG["comunas_cobertura"]:
        if comuna.lower() in low:
            out["comuna"] = comuna
            break
    for mod, kws in {"domicilio": ["a domicilio", "en casa", "a la casa", "vengan a"],
                     "colegio": ["en su colegio", "acompañamiento escolar", "tutor shadow"],
                     "online": ["online", "en línea", "en linea", "por zoom"]}.items():
        if any(k in low for k in kws):
            out["modality"] = mod
            break
    if needed_specialties(low) or any(k in low for k in
            ["preocupa", "problema", "dificultad", "cuesta", "no habla", "no se adapta"]):
        if not fam.get("concern") or len(t) > len(fam["concern"]):
            out["concern"] = t[:400]
    return out

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
def fmt_slot(dt):
    return f"{DIAS[dt.weekday()]} {dt.day} a las {dt.strftime('%H:%M')}"

# ------------------------------------------------- IA solo interpretativa
# La IA entiende; las reglas deciden. DeepSeek devuelve SOLO interpretación
# estructurada (intención + datos). Nunca texto para la familia ni acciones.
ARI_INTERPRETER_SYSTEM = """Eres un intérprete de lenguaje natural para The Kids Voice.
Tu ÚNICO trabajo es interpretar el mensaje de una familia y devolver JSON.
PROHIBIDO: redactar respuestas, decidir qué hacer, agendar, cotizar, diagnosticar,
prometer profesionales o asignar terapeutas. Eso lo hace un motor de reglas, no tú.
Devuelve SOLO este JSON:
{"intent":"saludo|informacion|precio|agendar|rechaza_llamada|tutor_shadow|clinico|riesgo|otro",
 "extracted":{"adult_name":null,"child_name":null,"child_age":null,"comuna":null,"modality":null},
 "concern_categories":["fonoaudiología|psicología infantil|terapia ocupacional|psicopedagogía|TEA"],
 "urgency":"baja|media|alta"}
Extrae solo datos que la familia dijo explícitamente; si no lo dijo, null.
modality solo puede ser "domicilio", "colegio" u "online" si la pidió explícitamente."""

def llm_provider():
    """Proveedor LLM: 'deepseek' (API, cerebro principal), 'ollama' (local
    opcional) o 'none' (planificador determinista de respaldo)."""
    provider = os.getenv("LLM_PROVIDER", "").lower()
    if provider in ("ollama", "deepseek", "none"):
        return provider
    if os.getenv("DEEPSEEK_API_KEY"):
        return "deepseek"
    if os.getenv("OLLAMA_URL"):
        return "ollama"
    return "none"

def llm_interpret(fam, message, history):
    """La IA solo interpreta. Devuelve interpretación saneada o None.
    Cualquier texto/acción que el modelo intente devolver se descarta."""
    provider = llm_provider()
    if provider == "none":
        return None
    user_content = json.dumps(
        {"ficha_actual": {k: fam.get(k) for k in
         ("adult_name", "child_name", "child_age", "comuna", "concern", "modality", "stage")},
         "historial": history[-6:], "mensaje": message}, ensure_ascii=False)
    messages = [{"role": "system", "content": ARI_INTERPRETER_SYSTEM},
                {"role": "user", "content": user_content}]
    try:
        if provider == "ollama":
            # Ollama (MIT) + modelo open-weights local: 100% open source.
            base = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
            payload = {"model": os.getenv("OLLAMA_MODEL", "qwen2.5:7b"),
                       "messages": messages, "stream": False, "format": "json",
                       "options": {"temperature": 0}}
            req = urllib.request.Request(base + "/api/chat",
                data=json.dumps(payload).encode(), method="POST",
                headers={"Content-Type": "application/json"})
            data = json.loads(urllib.request.urlopen(req, timeout=60).read())
            return sanitize_interpretation(json.loads(data["message"]["content"]))
        key = os.getenv("DEEPSEEK_API_KEY")
        if not key:
            return None
        payload = {"model": os.getenv("DEEPSEEK_MODEL", "deepseek-chat"),
                   "response_format": {"type": "json_object"}, "temperature": 0,
                   "messages": messages}
        req = urllib.request.Request("https://api.deepseek.com/chat/completions",
            data=json.dumps(payload).encode(), method="POST",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        data = json.loads(urllib.request.urlopen(req, timeout=25).read())
        return sanitize_interpretation(json.loads(data["choices"][0]["message"]["content"]))
    except Exception:
        return None

INTENTS = {"saludo","informacion","precio","agendar","rechaza_llamada",
           "tutor_shadow","clinico","riesgo","otro"}
CATEGORIES = {"fonoaudiología","psicología infantil","terapia ocupacional",
              "psicopedagogía","TEA"}

def sanitize_interpretation(raw):
    """Las reglas validan la interpretación: enums cerrados, rangos y listas.
    Se descarta cualquier 'reply'/'actions' que el modelo intente colar."""
    if not isinstance(raw, dict):
        return None
    ext_in = raw.get("extracted") or {}
    ext = {}
    for field in ("adult_name", "child_name"):
        v = ext_in.get(field)
        if isinstance(v, str) and re.fullmatch(r"[A-Za-zÁÉÍÓÚÑáéíóúñ ]{2,40}", v.strip()):
            ext[field] = v.strip().title()
    age = ext_in.get("child_age")
    if isinstance(age, int) and 1 <= age <= 18:
        ext["child_age"] = age
    comuna = ext_in.get("comuna")
    if isinstance(comuna, str):
        for c in CFG["comunas_cobertura"]:
            if c.lower() == comuna.strip().lower():
                ext["comuna"] = c
    if ext_in.get("modality") in ("domicilio", "colegio", "online"):
        ext["modality"] = ext_in["modality"]
    return {"intent": raw.get("intent") if raw.get("intent") in INTENTS else "otro",
            "extracted": ext,
            "concern_categories": [c for c in (raw.get("concern_categories") or [])
                                   if c in CATEGORIES],
            "urgency": raw.get("urgency") if raw.get("urgency") in ("baja","media","alta") else "baja"}

# ---------------------------------------------------------------- orquestador
def handle_message(phone, message, source=None, campaign=None, external_id=None):
    """Punto de entrada agéntico. Devuelve {reply, actions, family_id, stage}."""
    with LOCK:
        conn = db()
        try:
            if external_id and conn.execute("SELECT id FROM messages WHERE external_id=?",
                                            (external_id,)).fetchone():
                return {"reply": None, "actions": ["duplicado_ignorado"], "duplicate": True}
            fam = tool_upsert_family(conn, phone, source, campaign)
            conn.execute("INSERT INTO messages(family_id,direction,body,external_id,created_at)"
                         " VALUES(?,?,?,?,?)", (fam["id"], "in", message, external_id, now()))
            actions, low = [], message.lower()
            state = json.loads(fam.get("state") or "{}")

            # --- Agente Triage: reglas duras antes que cualquier conversación
            if any(w in low for w in RISK_WORDS):
                tool_handoff(conn, fam, "riesgo_urgencia", message)
                actions.append("derivar_humano:riesgo")
                reply = ("Gracias por contarme esto, es importante ❤️ Lo derivo ahora mismo a una "
                         "persona de nuestro equipo para que te contacte de inmediato. Si hay una "
                         "emergencia, por favor llama al 131 o acude al servicio de urgencia más cercano.")
                return finish(conn, fam, reply, actions)
            if "tutor shadow" in low and any(w in low for w in PRICE_WORDS + ["cuánto", "cuanto"]):
                actions.append("regla:tutor_shadow_sin_precio")
                reply = ("El Tutor Shadow es un acompañamiento muy personalizado en el colegio, por eso "
                         "no lo cotizamos por WhatsApp ❤️ Lo conversamos en la asesoría con el equipo, "
                         "sin compromiso, para entender bien lo que necesita tu niño/a. ¿Te ayudo a coordinarla?")
                return finish(conn, fam, reply, actions)
            if any(w in low for w in DIAGNOSIS_WORDS):
                tool_handoff(conn, fam, "consulta_clinica", message)
                actions.append("derivar_humano:clinico")
                reply = ("Entiendo tu preocupación ❤️ Yo no puedo diagnosticar ni indicar medicamentos; "
                         "eso lo evalúa una profesional con calma. Lo que sí puedo hacer es coordinarte "
                         "una asesoría con el equipo para orientarte bien. ¿Te parece?")
                return finish(conn, fam, reply, actions)

            declined = state.get("call_declined") or any(w in low for w in DECLINE_WORDS)
            if any(w in low for w in DECLINE_WORDS):
                state["call_declined"] = True
                actions.append("familia_rechaza_llamada")
            if any(w in low for w in PRICE_WORDS):
                if declined:
                    p = CFG["precio_evaluacion"]
                    actions.append("regla:precio_evaluacion_tras_rechazo")
                    reply = (f"Claro ❤️ La evaluación a domicilio tiene un valor de ${p['ISAPRE']:,} con "
                             f"ISAPRE y ${p['FONASA']:,} con FONASA. Incluye informe profesional. "
                             "Y cuando quieras, la asesoría con el equipo sigue disponible sin compromiso.")
                    reply = reply.replace(",", ".")
                    return finish(conn, fam, reply, actions, state)
                actions.append("regla:sin_precio_de_entrada")

            # --- Extracción (determinista + LLM) y actualización de ficha
            extracted = extract(message, fam)
            history = [r["body"] for r in conn.execute(
                "SELECT body FROM messages WHERE family_id=? ORDER BY id DESC LIMIT 6", (fam["id"],))][::-1]
            interp = llm_interpret(fam, message, history)
            if interp:
                for k, v in interp["extracted"].items():
                    extracted.setdefault(k, v)
                # La preocupación se guarda con las palabras de la familia,
                # nunca con texto inventado por la IA.
                if interp["concern_categories"] and not extracted.get("concern") and not fam.get("concern"):
                    extracted["concern"] = message[:400]
                actions.append(f"ia_interpreta:{llm_provider()}:{interp['intent']}")
            fam = tool_update_family(conn, fam, extracted)
            if extracted:
                actions.append("crm:actualizar_ficha")

            # --- Agente Agenda: ¿eligió un horario ofrecido?
            offered = state.get("offered_slots") or []
            chosen = None
            m = re.search(r"\b([123])\b", message)
            if offered and fam["stage"] == "offering_slots":
                if m and int(m.group(1)) <= len(offered):
                    chosen = datetime.fromisoformat(offered[int(m.group(1)) - 1])
                else:
                    for iso in offered:
                        dt = datetime.fromisoformat(iso)
                        if DIAS[dt.weekday()] in low or dt.strftime("%H:%M") in message:
                            chosen = dt
                            break
            if chosen:
                if not fam.get("adult_name"):
                    state["pending_slot"] = chosen.isoformat()
                    reply = "¡Perfecto! ❤️ ¿Me confirmas tu nombre para dejar la asesoría agendada a tu nombre?"
                    return finish(conn, fam, reply, actions, state)
                return book_and_reply(conn, fam, chosen, actions, state)
            if state.get("pending_slot") and fam.get("adult_name"):
                return book_and_reply(conn, fam, datetime.fromisoformat(state.pop("pending_slot")),
                                      actions, state)

            # --- Agente Ari: avanzar UN paso según lo que falte (máx. 7 mensajes)
            # La respuesta SIEMPRE sale de las reglas (plantillas auditables),
            # jamás del texto libre de la IA.
            reply = None
            stage, missing = next_stage(fam)
            if stage == "offering_slots":
                slots = available_slots(conn)
                state["offered_slots"] = [s.isoformat() for s in slots]
                options = "\n".join(f"{i+1}. {fmt_slot(s).capitalize()}" for i, s in enumerate(slots))
                name = fam.get("child_name") or "tu niño/a"
                prefix = ("Entiendo que quieras saber el valor ❤️ Primero conversemos sin compromiso: "
                          "cada niño es distinto y el plan se define tras conocer su caso, no por chat.\n"
                          if "regla:sin_precio_de_entrada" in actions else "")
                reply = prefix + (f"Gracias por confiarme esto ❤️ Lo que vive {name} merece ser conversado con "
                         f"calma y sin etiquetas. Te propongo una asesoría breve con {CFG['director']}, "
                         f"nuestro director, como una primera orientación profesional, sin compromiso.\n"
                         f"¿Cuál te acomoda?\n{options}\nRespóndeme con el número 🙂")
                actions.append("agenda:proponer_horarios")
            elif not reply:
                reply = scripted_reply(fam, missing)
            fam = tool_update_family(conn, fam, {"stage": stage})
            return finish(conn, fam, reply, actions, state)
        finally:
            conn.close()

def next_stage(fam):
    if not (fam.get("child_name") and fam.get("child_age")):
        return "identifying", "child"
    if not fam.get("comuna"):
        return "identifying", "comuna"
    if not fam.get("concern"):
        return "listening", "concern"
    return "offering_slots", None

def scripted_reply(fam, missing):
    if missing == "child":
        if fam["stage"] == "new" and not fam.get("child_name"):
            return ("¡Hola! Soy Ari, de The Kids Voice ❤️ Te leo y te acompaño. "
                    "Cuéntame, ¿cómo se llama tu niño/a y qué edad tiene? ¿Y en qué comuna viven?")
        return "Gracias ❤️ ¿Me confirmas el nombre de tu niño/a y su edad?"
    if missing == "comuna":
        return f"Gracias ❤️ ¿En qué comuna viven? Así vemos cómo acompañar mejor a {fam.get('child_name') or 'tu niño/a'}."
    if missing == "concern":
        return (f"Te entiendo, y no estás sola/o en esto ❤️ ¿Qué es lo que más te preocupa hoy de "
                f"{fam.get('child_name') or 'tu niño/a'}? Cuéntame con confianza, sin apuro.")
    return "Cuéntame un poquito más ❤️"

def book_and_reply(conn, fam, start, actions, state):
    appt_id = tool_book(conn, fam, start)
    if not appt_id:
        slots = available_slots(conn)
        state["offered_slots"] = [s.isoformat() for s in slots]
        options = "\n".join(f"{i+1}. {fmt_slot(s).capitalize()}" for i, s in enumerate(slots))
        return finish(conn, fam, f"Ese horario se acaba de ocupar 🙏 ¿Te acomoda alguno de estos?\n{options}",
                      actions + ["agenda:horario_ocupado"], state)
    actions.append("agenda:reservar_asesoria")
    end = start + timedelta(minutes=CFG["duracion_min"])
    integrations.easy_book_appointment(fam, start.isoformat(timespec="seconds"),
                                       end.isoformat(timespec="seconds"))
    integrations.espo_upsert_family(fam)
    integrations.emit_event("asesoria.agendada", fam,
                            {"starts_at": start.isoformat(timespec="seconds"),
                             "director": CFG["director"]}, ref=str(appt_id))
    integrations.matomo_track("asesoria_agendada", fam)
    matches = tool_propose_matches(conn, fam)
    if matches:
        actions.append(f"matching:{len(matches)}_propuestas_aprobacion_humana")
    fam = tool_update_family(conn, fam, {"stage": "booked"})
    state.pop("offered_slots", None)
    reply = (f"¡Listo, {fam.get('adult_name') or ''}! ❤️ Tu asesoría con {CFG['director']} quedó agendada "
             f"para el {fmt_slot(start)}. Te llegará la confirmación y un recordatorio por aquí. "
             f"El equipo ya tendrá la ficha de {fam.get('child_name') or 'tu niño/a'} para conversar con contexto. "
             "Si necesitas cambiar el horario, me escribes y lo movemos 🙂")
    return finish(conn, fam, reply, actions, state)

def finish(conn, fam, reply, actions, state=None):
    if state is not None:
        conn.execute("UPDATE families SET state=? WHERE id=?",
                     (json.dumps(state, ensure_ascii=False), fam["id"]))
    conn.execute("INSERT INTO messages(family_id,direction,body,created_at) VALUES(?,?,?,?)",
                 (fam["id"], "out", reply, now()))
    conn.commit()
    stage = conn.execute("SELECT stage FROM families WHERE id=?", (fam["id"],)).fetchone()["stage"]
    return {"reply": reply, "actions": actions, "family_id": fam["id"], "stage": stage}

# ---------------------------------------------------------------- panel CRM
DASHBOARD = """<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ari · CRM The Kids Voice</title>
<style>*{box-sizing:border-box}body{margin:0;font-family:system-ui,sans-serif;background:#fffbeb;color:#292524}
header{background:linear-gradient(135deg,#f59e0b,#f97316);color:#fff;padding:22px}
header h1{margin:0}main{max-width:1150px;margin:auto;padding:18px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:14px}
.card{background:#fff;border-radius:18px;padding:18px;box-shadow:0 8px 24px rgba(0,0,0,.07);margin-bottom:16px}
.num{font-size:34px;font-weight:800;color:#ea580c}table{width:100%;border-collapse:collapse;font-size:14px}
th,td{text-align:left;padding:9px;border-bottom:1px solid #fef3c7;vertical-align:top}
button{background:#f97316;color:#fff;border:0;padding:9px 15px;border-radius:999px;font-weight:700;cursor:pointer}
button.ghost{background:#e7e5e4;color:#44403c}input,textarea{width:100%;padding:11px;border:1px solid #fde68a;border-radius:12px;margin:6px 0}
.badge{background:#fef3c7;padding:3px 9px;border-radius:999px;font-size:12px;font-weight:700}
#chatlog{white-space:pre-wrap;background:#fffbeb;border-radius:12px;padding:12px;min-height:90px}</style></head>
<body><header><h1>☀️ Ari · The Kids Voice</h1><p>Contención inmediata · agenda · matching por competencias con aprobación humana</p></header>
<main><div class="grid" id="metrics"></div>
<section class="card"><h2>Probar a Ari (simulador de familia)</h2>
<input id="phone" value="+56900000001"><textarea id="msg" rows="2" placeholder="Hola, soy María, mi hijo Tomás tiene 6 años, vivimos en Las Condes y le cuesta comunicarse en el colegio"></textarea>
<button onclick="send()">Enviar a Ari</button><div id="chatlog"></div></section>
<section class="card"><h2>Asesorías agendadas</h2><div id="appts">Cargando…</div></section>
<section class="card"><h2>Matching por competencias — aprobación humana</h2><div id="matches">Cargando…</div></section>
<section class="card"><h2>Familias (fichas)</h2><div id="families">Cargando…</div></section>
<section class="card"><h2>Derivaciones a humano</h2><div id="handoffs">Cargando…</div></section><p style="color:#78716c;font-size:13px">Ari es software open source (MIT). La conexión de WhatsApp utiliza <b>Evolution API</b> (Apache 2.0) y el cerebro es la <b>API de DeepSeek</b> (Ollama local opcional de respaldo). Ver NOTICE.md.</p></main>
<script>
const token=new URLSearchParams(location.search).get('token')||localStorage.getItem('ariToken')||'';
if(token)localStorage.setItem('ariToken',token);
const H={'Content-Type':'application/json','Authorization':'Bearer '+token};
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
async function send(){const r=await fetch('/api/chat',{method:'POST',headers:H,body:JSON.stringify({phone:phone.value,message:msg.value,source:'simulador'})});
const d=await r.json();chatlog.textContent+='\\n👩 '+msg.value+'\\n☀️ Ari: '+(d.reply||JSON.stringify(d))+'\\n⚙️ '+(d.actions||[]).join(', ')+'\\n';msg.value='';load();}
async function decide(id,ok){await fetch('/api/matches/'+id+'/'+(ok?'approve':'reject'),{method:'POST',headers:H});load();}
function table(rows,cols){if(!rows.length)return '<p>Sin registros aún.</p>';
return '<table><tr>'+cols.map(c=>'<th>'+c[0]+'</th>').join('')+'</tr>'+rows.map(r=>'<tr>'+cols.map(c=>'<td>'+c[1](r)+'</td>').join('')+'</tr>').join('')+'</table>';}
async function load(){const d=await(await fetch('/api/dashboard',{headers:H})).json();if(d.error){document.body.innerHTML='<main><div class=card>Acceso protegido: abre el panel con ?token=TU_TOKEN</div></main>';return}
metrics.innerHTML=Object.entries(d.metrics).map(([k,v])=>'<section class=card><div class=num>'+v+'</div><p>'+k+'</p></section>').join('');
appts.innerHTML=table(d.appointments,[['Cuándo',r=>esc(r.starts_at)],['Familia',r=>esc(r.adult_name||r.phone)],['Niño/a',r=>esc(r.child_name)],['Calendario',r=>'<span class=badge>'+esc(r.calendar_status)+'</span>']]);
matches.innerHTML=table(d.matches,[['Familia',r=>esc(r.adult_name||r.phone)+' · '+esc(r.child_name)],['Profesional propuesta',r=>esc(r.therapist)],['Score',r=>r.score],['Por qué',r=>esc(r.reasons)],['Estado',r=>esc(r.status)==='pending_human_approval'?'<button onclick="decide('+r.id+',true)">Aprobar</button> <button class=ghost onclick="decide('+r.id+',false)">Rechazar</button>':esc(r.status)]]);
families.innerHTML=table(d.families,[['Familia',r=>esc(r.adult_name||'—')+'<br><small>'+esc(r.phone)+'</small>'],['Niño/a',r=>esc(r.child_name||'—')+' ('+esc(r.child_age||'—')+')'],['Comuna',r=>esc(r.comuna||'—')],['Preocupación',r=>esc(r.concern||'—')],['Etapa',r=>'<span class=badge>'+esc(r.stage)+'</span>'],['Origen',r=>esc(r.source||'—')+' '+esc(r.campaign||'')]]);
handoffs.innerHTML=table(d.handoffs,[['Motivo',r=>esc(r.reason)],['Detalle',r=>esc(r.detail)],['Estado',r=>esc(r.status)]]);}
load();setInterval(load,20000);
</script></body></html>"""

def dashboard_data(conn):
    q = lambda sql: [dict(r) for r in conn.execute(sql)]
    metrics = {
        "Familias atendidas": conn.execute("SELECT COUNT(*) c FROM families").fetchone()["c"],
        "Asesorías agendadas": conn.execute("SELECT COUNT(*) c FROM appointments WHERE status='booked'").fetchone()["c"],
        "Matching por aprobar": conn.execute("SELECT COUNT(*) c FROM matches WHERE status='pending_human_approval'").fetchone()["c"],
        "Derivaciones abiertas": conn.execute("SELECT COUNT(*) c FROM handoffs WHERE status='open'").fetchone()["c"],
        "Mensajes respondidos": conn.execute("SELECT COUNT(*) c FROM messages WHERE direction='out'").fetchone()["c"],
    }
    return {"metrics": metrics,
            "families": q("SELECT * FROM families ORDER BY id DESC LIMIT 100"),
            "appointments": q("SELECT a.*,f.adult_name,f.child_name,f.phone FROM appointments a "
                              "JOIN families f ON f.id=a.family_id ORDER BY a.starts_at"),
            "matches": q("SELECT m.*,t.name therapist,f.adult_name,f.child_name,f.phone FROM matches m "
                         "JOIN therapists t ON t.id=m.therapist_id JOIN families f ON f.id=m.family_id "
                         "ORDER BY m.score DESC"),
            "handoffs": q("SELECT * FROM handoffs ORDER BY id DESC LIMIT 50")}

# ---------------------------------------------------------------- HTTP
def authorized(handler):
    token = os.getenv("ADMIN_TOKEN")
    if not token:
        return True
    given = handler.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    if not given and "token=" in handler.path:
        given = handler.path.split("token=", 1)[1].split("&")[0]
    return hmac.compare_digest(given, token)

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return {}

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/panel"):
            body = DASHBOARD.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/health":
            return self.send_json({"ok": True, "service": "ari-kids-voice",
                                   "llm": llm_provider(),
                                   "whatsapp": bool(os.getenv("EVOLUTION_URL")),
                                   "integrations": integrations.integrations_status()})
        if not authorized(self):
            return self.send_json({"error": "no_autorizado"}, 401)
        conn = db()
        try:
            if path == "/api/dashboard":
                return self.send_json(dashboard_data(conn))
            if path == "/api/metrics":
                return self.send_json(dashboard_data(conn)["metrics"])
            return self.send_json({"error": "no_encontrado"}, 404)
        finally:
            conn.close()

    def do_POST(self):
        path = self.path.split("?")[0]
        data = self.read_json()
        # Webhook Evolution API (WhatsApp oficial vinculado por QR)
        if path == "/webhook/evolution":
            secret = os.getenv("WEBHOOK_SECRET")
            if secret and self.headers.get("x-webhook-secret") != secret:
                return self.send_json({"error": "no_autorizado"}, 401)
            d = data.get("data") or {}
            key = d.get("key") or {}
            if key.get("fromMe"):
                return self.send_json({"ok": True, "ignored": "propio"})
            phone = (key.get("remoteJid") or "").split("@")[0]
            msg = ((d.get("message") or {}).get("conversation")
                   or ((d.get("message") or {}).get("extendedTextMessage") or {}).get("text") or "")
            if not phone or not msg:
                return self.send_json({"ok": True, "ignored": "sin_texto"})
            result = handle_message("+" + phone, msg, source="whatsapp",
                                    external_id=key.get("id"))
            if result.get("reply"):
                evolution_send(phone, result["reply"])
            return self.send_json({"ok": True, "actions": result["actions"]})
        # Lead de Meta Ads (click-to-WhatsApp / lead form) con atribución
        if path == "/webhook/meta-lead":
            result = handle_message(data.get("phone", ""), data.get("message", "Hola, quiero información"),
                                    source="meta_ads", campaign=data.get("campaign"))
            return self.send_json(result)
        if not authorized(self):
            return self.send_json({"error": "no_autorizado"}, 401)
        if path == "/api/chat":
            if not data.get("phone") or not data.get("message"):
                return self.send_json({"error": "faltan phone/message"}, 400)
            return self.send_json(handle_message(data["phone"], data["message"],
                                                 data.get("source"), data.get("campaign")))
        m = re.match(r"/api/matches/(\d+)/(approve|reject)$", path)
        if m:
            conn = db()
            try:
                status = "approved_by_human" if m.group(2) == "approve" else "rejected_by_human"
                conn.execute("UPDATE matches SET status=?,decided_at=? WHERE id=?",
                             (status, now(), int(m.group(1))))
                row = conn.execute("SELECT family_id FROM matches WHERE id=?", (int(m.group(1)),)).fetchone()
                if row:
                    audit(conn, row["family_id"], "humano", status, f"match {m.group(1)}")
                conn.commit()
                return self.send_json({"ok": True, "status": status})
            finally:
                conn.close()
        if path == "/api/therapists":
            conn = db()
            try:
                cur = conn.execute(
                    "INSERT INTO therapists(name,specialties,age_min,age_max,modalities,comunas,approach,experience_years)"
                    " VALUES(?,?,?,?,?,?,?,?)",
                    (data["name"], json.dumps(data.get("specialties", []), ensure_ascii=False),
                     data.get("age_min"), data.get("age_max"),
                     json.dumps(data.get("modalities", []), ensure_ascii=False),
                     json.dumps(data.get("comunas", []), ensure_ascii=False),
                     data.get("approach"), data.get("experience_years")))
                conn.commit()
                return self.send_json({"ok": True, "id": cur.lastrowid})
            finally:
                conn.close()
        return self.send_json({"error": "no_encontrado"}, 404)

def seed_demo_therapists(conn):
    """SOLO para demo/pruebas. En producción se cargan las profesionales reales."""
    demo = [
        ("Profesional Demo 1 (fonoaudiología)", ["fonoaudiología", "TEA"], 3, 12,
         ["domicilio", "colegio", "online"], ["Las Condes", "Vitacura", "Providencia"], "juego", 8),
        ("Profesional Demo 2 (psicopedagogía)", ["psicopedagogía", "psicología infantil"], 5, 14,
         ["colegio", "online"], ["Las Condes", "Ñuñoa", "La Reina"], "escolar", 6),
        ("Profesional Demo 3 (terapia ocupacional)", ["terapia ocupacional", "TEA"], 2, 10,
         ["domicilio", "online"], ["Lo Barnechea", "Vitacura"], "sensorial", 10),
    ]
    for name, specs, amin, amax, mods, comunas, approach, exp in demo:
        if not conn.execute("SELECT id FROM therapists WHERE name=?", (name,)).fetchone():
            conn.execute("INSERT INTO therapists(name,specialties,age_min,age_max,modalities,comunas,approach,experience_years)"
                         " VALUES(?,?,?,?,?,?,?,?)",
                         (name, json.dumps(specs, ensure_ascii=False), amin, amax,
                          json.dumps(mods, ensure_ascii=False), json.dumps(comunas, ensure_ascii=False),
                          approach, exp))
    conn.commit()

if __name__ == "__main__":
    conn = db()
    if os.getenv("ARI_SEED_DEMO") == "1":
        seed_demo_therapists(conn)
    conn.close()
    port = int(os.getenv("PORT", "3001"))
    print(f"Ari · The Kids Voice en http://0.0.0.0:{port}  (LLM: {bool(os.getenv('DEEPSEEK_API_KEY'))})")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
