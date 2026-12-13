# Arquitectura modular open source — The Kids Voice

Principio: **una función, un sistema maduro; una sola pieza a medida**.
La única pieza propia es el motor de reglas de Ari, porque ningún sistema
existente modela contención terapéutica + precio/Tutor Shadow + matching por
competencias con aprobación humana. DeepSeek **solo interpreta** lenguaje
natural (JSON cerrado); las reglas deciden y ejecutan.

Compatibilidad exigida a cada módulo: Docker, REST API y/o webhooks,
PostgreSQL/MySQL, interfaz en español cuando la usa el equipo, licencia
open source real (no fair-code) y salida de datos sin encierro.

## Descomposición por función
| # | Función | Sistema elegido | Licencia | Alternativas revisadas y por qué no |
|---|---|---|---|---|
| 1 | Canal WhatsApp (QR, webhook, envío) | **Evolution API** | Apache 2.0 + aviso de uso | WAHA (Apache limpio, pero motor navegador pesado y cambio sin beneficio); ZapFlow (CRM de ventas genérico) |
| 2 | Interpretación IA | **API DeepSeek** | Servicio externo | Ollama local (descartado por el usuario: pesado); IA que redacta/decide (prohibido por diseño) |
| 3 | Reglas clínicas/comerciales, triage, matching | **Ari Rules Engine (este repo)** | MIT | n8n (fair-code, no open source); agentes de Evo CRM/Chatwoot Captain (deciden y/o de pago) |
| 4 | Inbox humano y derivaciones | **Chatwoot** | MIT core | Evo CRM Community (6 servicios, IA que decide); ZapFlow (ventas) |
| 5 | CRM: familias, niños, terapeutas, competencias, campañas | **EspoCRM** | AGPL-3.0 | Twenty (moderno TypeScript/Postgres, pero más joven y con partes enterprise); ERPNext (ERP completo, sobra en fase 1) |
| 6 | Agenda de profesionales y servicios | **Easy!Appointments** | GPL-3.0 | clinic-booking (proyecto chico, Supabase); Cal.com (licencia/ediciones cambiantes) |
| 7 | Sincronización calendario | Easy!Appointments ↔ **Google Calendar** / CalDAV | — | Solo ICS (queda como respaldo) |
| 8 | Automatizaciones no clínicas (recordatorios, lead→CRM, avisos) | **Activepieces** | MIT core | n8n (fair-code); reglas críticas nunca viven aquí, viven en Ari |
| 9 | Fichas y documentos por niño | **Nextcloud** (transición desde Google Drive) | AGPL-3.0 | Seguir solo en Drive (caos de búsqueda ya vivido); Paperless-ngx (archivo, no colaboración) |
| 10 | Formularios de intake/satisfacción | **Formbricks** (fase 2) | AGPL-3.0 core | Google Forms (datos fuera); intake principal sigue siendo WhatsApp |
| 11 | Videollamada de asesoría/sesiones | **Jitsi Meet** (fase 2) | Apache 2.0 | Zoom/Meet (dependencia externa); BigBlueButton (más pesado, pensado en clases) |
| 12 | Analítica web y embudo Meta Ads | **Matomo** + atribución en Ari/EspoCRM | GPL-3.0 | PostHog (self-host pesado/no soportado oficialmente); GA4 (datos de Google) |
| 13 | Identidad y roles (SSO) | Cuentas nativas fase 1 → **Keycloak** fase 2 | Apache 2.0 | SSO en varios sistemas es enterprise; no forzar en fase 1 |
| 14 | Notificaciones multicanal | WhatsApp/email fase 1 → **Novu** si escala | MIT core | Novu hoy: 6 servicios para un problema chico |
| 15 | Historia clínica interoperable | **Medplum FHIR** (fase 3, solo si escala) | Apache 2.0 | OpenEMR/ERPNext Healthcare (completos pero monolíticos para esta etapa) |
| 16 | Backoffice/facturación | ERPNext Healthcare (solo si lo piden) | GPL-3.0 | Odoo Community (módulos clave enterprise) |
| 17 | Sitio web | Reparar el actual (HTTP 500) + Matomo + clic a WhatsApp con UTM | Según stack actual | Rehacer sin acceso al hosting: no |
| 18 | Infraestructura | Docker Compose → Kubernetes si escala; PostgreSQL, Redis/Valkey, S3/MinIO, Caddy/Traefik, Prometheus/Grafana, restic | Varias open source | Un monolito por función no; cada módulo se despliega y respalda por separado |

## Fuente única de verdad por dominio
- Conversación y estado de Ari → Ari + Evolution; espejo humano en Chatwoot.
- Familia / niño / terapeuta / competencias / match / campaña → EspoCRM.
- Disponibilidad y cita → Easy!Appointments (Ari solo pide horarios y reserva por API).
- Documentos y fichas → Nextcloud (Google Drive durante la transición).
- Historia clínica futura → Medplum en formato FHIR.
- Métricas → Matomo (web) + campos de campaña en EspoCRM (conversión real).

## Contratos entre módulos (eventos idempotentes)
`lead.recibido` → `familia.creada` → `interpretacion.completada` →
`asesoria.propuesta` → `asesoria.agendada` → `match.propuesto` →
`match.aprobado|rechazado` → `derivacion.abierta` → `recordatorio.enviado`.
Cada evento lleva ID único; reintentar nunca duplica familia, cita ni match.

## Fases de despliegue
- **Fase 1 (lo vendido, $1.000 + $200/mes):** Evolution + Ari reglas +
  DeepSeek interpretativo + EspoCRM + Easy!Appointments/Google Calendar +
  Chatwoot + Activepieces (recordatorios/avisos) + Matomo + web reparada.
  Servidor recomendado: 4 vCPU / 8 GB RAM, respaldos diarios fuera del VPS.
- **Fase 2:** Nextcloud (migración Drive), Jitsi, Formbricks, Keycloak.
- **Fase 3 (escala Chile→México / portal pacientes):** Medplum FHIR,
  Novu, Kubernetes, ERPNext solo si piden facturación/HR.

## Reglas que ningún módulo puede saltarse
Sin diagnóstico ni medicación por IA; sin precio de entrada; evaluación
ISAPRE/FONASA solo tras rechazar la llamada; Tutor Shadow nunca cotizado por
WhatsApp; riesgo → humano inmediato; matching propone, humano aprueba;
la IA interpreta, las reglas deciden. Licencias copyleft (GPL/AGPL) se
respetan corriendo cada sistema como servicio separado por API, sin mezclar
su código en el repo MIT de Ari.
