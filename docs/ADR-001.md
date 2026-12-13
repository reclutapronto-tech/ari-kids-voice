# ADR-001 · Arquitectura definitiva de Ari

Decisión revisada con ChatGPT el 2026-12-12 (hilo «Ari The Kids Voice —
arquitectura modular open source»). Conclusión: la selección tecnológica se
mantiene; se agrega una capa de integración propia antes de conectar los
productos entre sí.

## Responsabilidades (un solo cerebro operativo)
| Componente | Responsabilidad |
|---|---|
| DeepSeek API | Interpretar lenguaje natural (JSON cerrado) |
| Ari Rules Engine | Decidir: contención, triage, precios, matching, derivación |
| Ari Integration Gateway | Coordinar: eventos, idempotencia, correlación, inbox/outbox |
| Evolution API | Comunicar por WhatsApp |
| Chatwoot | Atención humana |
| EspoCRM | Relaciones y gestión (familias, niños, competencias) |
| Easy!Appointments | Disponibilidad y citas |
| Activepieces | Automatización administrativa, nunca clínica |
| Matomo | Analítica sin datos identificables |

Ningún módulo externo decide temas clínicos, comerciales ni de asignación.

## Identidad
Contacto ≠ familia ≠ niño ≠ conversación ≠ caso. IDs internos propios
(`ari_contact_id`, `ari_family_id`, `ari_child_id`, `ari_conversation_id`,
`ari_case_id`, `ari_therapist_id`, `ari_appointment_id`, `ari_event_id`);
los IDs de cada producto se guardan como referencias externas. El teléfono
de WhatsApp nunca es el identificador único del niño: una familia puede
tener varios niños, tutores y números.

## Eventos
Envoltura común versionada: `event_id`, `event_type`, `event_version`,
`occurred_at`, `source`, `correlation_id`, `causation_id`,
`idempotency_key`, `actor`, `payload`. Catálogo mínimo:
`whatsapp.message.received`, `conversation.created/assigned/
human_takeover/human_released`, `intent.interpreted/rejected`,
`family.created`, `child.linked`, `triage.completed`,
`human.approval.requested`, `therapist.match.proposed/approved`,
`appointment.slot.reserved/confirmed/cancelled/rescheduled`,
`consent.granted/revoked`, `automation.failed`.
Inbox + outbox transaccional + dead-letter en la base de Ari; sin Kafka.

## Conversación: máquina de estados
`NEW → BOT_ACTIVE → HUMAN_PENDING → HUMAN_ACTIVE → HUMAN_RESOLVED →
BOT_ACTIVE → CLOSED`. Volver a BOT_ACTIVE exige liberación explícita del
agente humano; Ari nunca responde encima de una persona atendiendo.

## DeepSeek
Solo fragmentos mínimos necesarios, nunca la conversación completa ni
antecedentes del niño. Salida validada localmente contra esquema cerrado
(intención del catálogo, campos y rangos permitidos, sin propiedades extra).
Una intención interpretada nunca es una autorización; la confianza del
modelo es informativa, no decisoria.

## Privacidad (datos de menores)
Consentimiento y finalidad registrados, representantes legales, separación
administrativo/clínico, roles, auditoría de accesos, retención/eliminación,
cifrado en tránsito y reposo, exportación/eliminación, y revisión de la
Ley 21.719 de Chile y de transferencias internacionales (DeepSeek) antes
de operar con datos reales. En desarrollo local: cero datos reales de niños.

## Fuera de fase 1
Agentes autónomos que decidan, historia clínica en CRM/bot, automatización
clínica en Activepieces, analítica identificable en Matomo, Kubernetes/
Kafka/microservicios innecesarios. Gateway + Rules Engine + workers parten
como monolito modular (este repo) con adaptadores por producto.

## Criterios para publicar/operar
Contratos versionados, reglas probadas sin DeepSeek, idempotencia en
eventos críticos, separación contacto/familia/niño, takeover humano
probado, reservas concurrentes y sync de calendario probados, auditoría,
secretos fuera del repo, backups y licencias documentadas (NOTICE.md).
