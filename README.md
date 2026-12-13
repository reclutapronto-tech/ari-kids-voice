# Ari · The Kids Voice — sistema agéntico open source (MIT)

Resuelve lo conversado con el centro: **ninguna familia afligida queda en visto**,
la tecnología contiene/escucha/ordena y **la decisión clínica queda en humanos**.
Esto no es Uber ni un Tinder de terapias: la asignación es por competencias y
siempre con aprobación humana.

## Los 7 agentes
1. **Ari Contención** — responde al instante por WhatsApp, tono cálido, escucha,
   valida y guía en ≤7 mensajes a la asesoría con el equipo. No vende, no diagnostica.
2. **Triage/Seguridad** — riesgo/urgencia → derivación inmediata + 131; consultas
   clínicas/diagnóstico/medicación → humano; sin precio de entrada; precio de
   evaluación (ISAPRE $44.990 / FONASA $34.990) solo si la familia rechaza la
   llamada; **Tutor Shadow nunca se cotiza por WhatsApp**.
3. **Agenda** — propone horarios reales del equipo (sin choques), reserva, genera
   ICS y crea el evento en Google Calendar cuando el centro entrega credenciales;
   avisa al equipo por WhatsApp.
4. **Matching por competencias** — cruza especialidad (TEA, comunicación, conducta…),
   edad, modalidad (domicilio/colegio/online), comuna, experiencia. Propone el
   top 3 con razones en el panel; **el equipo del centro aprueban o rechazan**. Nunca auto-asigna.
5. **CRM/Ficha** — familia, niño, edad, comuna, preocupación, etapa, origen y
   línea de tiempo completa de mensajes. Panel web instalable, amarillo/naranja.
6. **Ads Intake** — atribución Meta Ads (campaña/comuna) y métricas de embudo;
   probado con ráfaga de 60 familias (el volumen que antes quedó sin respuesta).
7. **Supervisor** — auditoría de cada acción agéntica, derivaciones y avisos.

## Open source de punta a punta
Código MIT, Python + SQLite y WhatsApp vía **Evolution API** (Apache 2.0):
todo el software es open source y auto-hospedable. El cerebro es la
**API de DeepSeek** (decisión del proyecto); Ollama local y el planificador
determinista quedan solo como respaldo si la API falla. Google Calendar es
opcional. Detalle y avisos de licencia en `NOTICE.md`.

## La IA solo interpreta; las reglas deciden
DeepSeek **no redacta respuestas ni decide nada**: solo interpreta el lenguaje
natural de la familia y devuelve JSON cerrado (intención, datos explícitos,
categorías de preocupación, urgencia). El motor de reglas —determinista,
auditable y testeado— valida esa interpretación (enums, rangos, comunas de
cobertura) y es el único que responde con plantillas, agenda, aplica precios,
deriva a humano y propone matching. Si el modelo intenta colar texto libre o
acciones, se descartan. Sin IA, el extractor por reglas sigue funcionando.

## Probar ahora (sin instalar nada)
```bash
python3 demo.py                 # familia de Meta Ads → asesoría agendada + matching
python3 -m unittest discover -s tests -v
ARI_SEED_DEMO=1 python3 app.py  # panel en http://localhost:3001/panel
```
En el panel hay un simulador de familia para conversar con Ari y ver las
acciones agénticas en vivo, las citas, el matching por aprobar y las fichas.

## Ponerlo en producción (cuando el centro acepte la propuesta)
1. VPS: `cp .env.example .env`, completar token admin y Evolution; clave DeepSeek en el servidor (cerebro principal).
2. `docker compose up -d --build` (Ari + Evolution API).
3. Vincular el WhatsApp oficial **+56 9 XXXX XXXX** por QR en Evolution
   (instancia `ari-kids-voice`); el número vinculado se convierte en Ari.
   Webhook de la instancia → `http://ari:3001/webhook/evolution`.
4. Cargar las **profesionales reales** (nombre, especialidades, edades,
   modalidades, comunas, experiencia) vía `POST /api/therapists`.
   Las "Demo" solo existen con `ARI_SEED_DEMO=1`, nunca en producción.
5. Google Calendar: `GOOGLE_CALENDAR_ID` + `GOOGLE_ACCESS_TOKEN` del centro
   (o webhook n8n/Make). Sin eso, cada cita queda con ICS listo y estado
   `pending_credentials` visible en el panel — no se finge la conexión.
6. Meta Ads: campaña ABC1 click-to-WhatsApp; el primer mensaje puede traer la
   campaña y Ari la guarda en la ficha (`source=meta_ads`).
7. Reparar thekidsvoice.cl (HTTP 500) antes de lanzar campañas — incluido en
   la propuesta; requiere acceso al hosting/dominio.

## Lo que falta y no depende del código
- Aceptación de la propuesta y anticipo del centro.
- Accesos prometidos: WhatsApp oficial (QR), Meta Business, Google Calendar/Drive,
  hosting del sitio.
- Datos reales: profesionales y competencias, horarios del equipo,
  comunas de cobertura definitivas.
- Clave DeepSeek puesta en el servidor (nunca por chat).

Primera meta del centro: *"logré llamar a una primera mamá o papá
que fue agendada por la IA y funcionó, tal como si lo hubiera hecho mi secretaria"*.

## Arquitectura modular (cada función, un sistema maduro)
Ari es el motor de reglas; el resto son sistemas open source maduros
conectados por API/webhooks con eventos idempotentes (`integrations.py`):
Evolution API (WhatsApp) · Chatwoot (inbox humano) · EspoCRM (CRM/fichas/
competencias) · Easy!Appointments (agenda + Google Calendar) ·
Activepieces (automatizaciones no clínicas) · Matomo (analítica).
Fase 2: Nextcloud, Jitsi, Formbricks, Keycloak. Fase 3: Medplum FHIR, Novu.
Matriz completa y alternativas descartadas: `ARQUITECTURA_MODULAR.md` y
`DECISION_SISTEMAS.md`.

Stack completo en Docker:
```bash
cp deploy/.env.modular.example .env   # completar secretos en el servidor
docker compose -f deploy/docker-compose.modular.yml --profile full up -d
```
Cada integración es opcional: sin sus variables, Ari sigue atendiendo.
