#!/usr/bin/env python3
"""
Adaptadores modulares de Ari (MIT).

Cada sistema externo es opcional y se activa solo con variables de entorno.
Si un módulo no está configurado o falla, Ari sigue atendiendo familias:
ninguna integración puede tumbar la contención. Las reglas clínicas viven
en app.py; aquí solo hay transporte hacia los sistemas de cada función:

  EspoCRM          -> CRM: familias/niños/terapeutas/competencias/campañas
  Easy!Appointments -> agenda de profesionales y servicios
  Chatwoot         -> inbox humano y derivaciones
  Activepieces     -> automatizaciones NO clínicas (recordatorios, avisos)
  Matomo           -> analítica web/embudo

Eventos idempotentes: cada evento lleva event_id determinista
(evento + familia + referencia) para que reintentar nunca duplique.
"""
import hashlib, json, os, urllib.request, urllib.error, urllib.parse


def _request(method, url, body=None, headers=None, timeout=10):
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            try:
                return {"ok": 200 <= r.status < 300, "status": r.status,
                        "data": json.loads(raw) if raw else {}}
            except json.JSONDecodeError:
                return {"ok": 200 <= r.status < 300, "status": r.status, "data": raw[:500]}
    except urllib.error.HTTPError as e:
        return {"ok": False, "status": e.code, "error": e.read().decode("utf-8", "replace")[:500]}
    except Exception as e:  # red caída, DNS, timeout: nunca propagar
        return {"ok": False, "status": 0, "error": str(e)[:300]}


def event_id(event, family_id, ref=""):
    return hashlib.sha256(f"{event}:{family_id}:{ref}".encode()).hexdigest()[:32]


# ------------------------------------------------------------------ eventos
def emit_event(event, family, payload=None, ref=""):
    """Publica el evento a Activepieces (automatizaciones no clínicas)."""
    url = os.getenv("ACTIVEPIECES_WEBHOOK_URL")
    body = {"event": event,
            "event_id": event_id(event, family.get("id"), ref),
            "family": {k: family.get(k) for k in
                       ("id", "phone", "adult_name", "child_name", "child_age",
                        "comuna", "stage", "source", "campaign")},
            "payload": payload or {}}
    if not url:
        return {"ok": False, "skipped": "activepieces_no_configurado", "event_id": body["event_id"]}
    headers = {"X-Ari-Event-Id": body["event_id"]}
    secret = os.getenv("ACTIVEPIECES_WEBHOOK_SECRET")
    if secret:
        headers["Authorization"] = f"Bearer {secret}"
    res = _request("POST", url, body, headers)
    res["event_id"] = body["event_id"]
    return res


# ------------------------------------------------------------------ EspoCRM
def espo_upsert_family(family):
    """Crea/actualiza el Lead de la familia en EspoCRM (fuente CRM)."""
    base, key = os.getenv("ESPOCRM_URL"), os.getenv("ESPOCRM_API_KEY")
    if not base or not key:
        return {"ok": False, "skipped": "espocrm_no_configurado"}
    base = base.rstrip("/")
    headers = {"X-Api-Key": key}
    phone = family.get("phone") or ""
    found = _request("GET", f"{base}/api/v1/Lead?where[0][type]=equals"
                            f"&where[0][attribute]=phoneNumber&where[0][value]={urllib.parse.quote(phone)}"
                            "&maxSize=1", headers=headers)
    record = {
        "firstName": (family.get("adult_name") or "Familia").split(" ")[0],
        "lastName": " ".join((family.get("adult_name") or "Kids Voice").split(" ")[1:]) or "Kids Voice",
        "phoneNumber": phone,
        "description": (f"Niño/a: {family.get('child_name') or '—'} ({family.get('child_age') or '—'} años) · "
                        f"Comuna: {family.get('comuna') or '—'} · Preocupación: {family.get('concern') or '—'} · "
                        f"Etapa Ari: {family.get('stage') or '—'} · Origen: {family.get('source') or '—'} "
                        f"{family.get('campaign') or ''}"),
        "source": "Web Site" if family.get("source") else "Existing Customer",
    }
    rows = (found.get("data") or {}).get("list") or []
    if rows:
        return _request("PUT", f"{base}/api/v1/Lead/{rows[0]['id']}", record, headers)
    return _request("POST", f"{base}/api/v1/Lead", record, headers)


# --------------------------------------------------------- Easy!Appointments
def easy_book_appointment(family, start_iso, end_iso):
    """Reserva la asesoría en Easy!Appointments (fuente de agenda)."""
    base = os.getenv("EASYAPPOINTMENTS_URL")
    user, password = os.getenv("EASYAPPOINTMENTS_USER"), os.getenv("EASYAPPOINTMENTS_PASSWORD")
    service_id, provider_id = os.getenv("EASYAPPOINTMENTS_SERVICE_ID"), os.getenv("EASYAPPOINTMENTS_PROVIDER_ID")
    if not base or not user or not service_id or not provider_id:
        return {"ok": False, "skipped": "easyappointments_no_configurado"}
    import base64
    auth = base64.b64encode(f"{user}:{password or ''}".encode()).decode()
    body = {"start": start_iso, "end": end_iso,
            "serviceId": int(service_id), "providerId": int(provider_id),
            "customer": {"firstName": (family.get("adult_name") or "Familia").split(" ")[0],
                         "lastName": " ".join((family.get("adult_name") or "Kids Voice").split(" ")[1:]) or "Kids Voice",
                         "phone": family.get("phone") or "",
                         "notes": f"Ari · niño/a {family.get('child_name') or '—'} · {family.get('comuna') or '—'}"},
            "notes": "Asesoría agendada por Ari (reglas deterministas, IA solo interpretativa)"}
    return _request("POST", f"{base.rstrip('/')}/index.php/api/v1/appointments", body,
                    {"Authorization": f"Basic {auth}"})


# ------------------------------------------------------------------ Chatwoot
def chatwoot_handoff(family, reason, detail=""):
    """Abre/actualiza contacto y conversación en Chatwoot para el humano."""
    base, token, account = (os.getenv("CHATWOOT_URL"), os.getenv("CHATWOOT_API_TOKEN"),
                            os.getenv("CHATWOOT_ACCOUNT_ID"))
    inbox = os.getenv("CHATWOOT_INBOX_ID")
    if not base or not token or not account:
        return {"ok": False, "skipped": "chatwoot_no_configurado"}
    base, headers = base.rstrip("/"), {"api_access_token": token}
    contact = _request("POST", f"{base}/api/v1/accounts/{account}/contacts",
                       {"name": family.get("adult_name") or family.get("phone"),
                        "phone_number": family.get("phone")}, headers)
    contact_id = ((contact.get("data") or {}).get("payload") or {}).get("contact", {}).get("id") \
        or (contact.get("data") or {}).get("id")
    if not inbox or not contact_id:
        return {"ok": bool(contact_id), "contact_id": contact_id, "skipped": "sin_inbox_o_contacto"}
    conv = _request("POST", f"{base}/api/v1/accounts/{account}/conversations",
                    {"inbox_id": int(inbox), "contact_id": contact_id,
                     "additional_attributes": {"ari_reason": reason, "ari_detail": detail,
                                               "child": family.get("child_name"),
                                               "comuna": family.get("comuna")}}, headers)
    conv_id = (conv.get("data") or {}).get("id")
    if conv_id:
        _request("POST", f"{base}/api/v1/accounts/{account}/conversations/{conv_id}/messages",
                 {"content": f"Derivación Ari: {reason}. {detail}", "message_type": "outgoing",
                  "private": True}, headers)
    return {"ok": bool(conv_id), "conversation_id": conv_id, "contact_id": contact_id}


# ------------------------------------------------------------------- Matomo
def matomo_track(event, family=None, campaign=None):
    """Evento de embudo en Matomo (sin datos clínicos, solo conversión)."""
    base, site = os.getenv("MATOMO_URL"), os.getenv("MATOMO_SITE_ID")
    if not base or not site:
        return {"ok": False, "skipped": "matomo_no_configurado"}
    params = {"idsite": site, "rec": "1", "e_c": "ari", "e_a": event,
              "e_n": campaign or (family or {}).get("campaign") or "",
              "url": "https://thekidsvoice.cl/ari"}
    token = os.getenv("MATOMO_TOKEN")
    if token:
        params["token_auth"] = token
    return _request("GET", f"{base.rstrip('/')}/matomo.php?{urllib.parse.urlencode(params)}")


def integrations_status():
    return {
        "espocrm": bool(os.getenv("ESPOCRM_URL") and os.getenv("ESPOCRM_API_KEY")),
        "easyappointments": bool(os.getenv("EASYAPPOINTMENTS_URL")),
        "chatwoot": bool(os.getenv("CHATWOOT_URL") and os.getenv("CHATWOOT_API_TOKEN")),
        "activepieces": bool(os.getenv("ACTIVEPIECES_WEBHOOK_URL")),
        "matomo": bool(os.getenv("MATOMO_URL") and os.getenv("MATOMO_SITE_ID")),
    }
