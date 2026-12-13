# Decisión de sistemas open source — Ari / The Kids Voice

Requisito del cliente: contención inmediata por WhatsApp sin vender ni
diagnosticar, asesoría humana con el equipo, asignación por competencias con
aprobación humana, agenda/Calendar, fichas ordenadas y Meta Ads sin dejar
familias en visto. Arquitectura del proyecto: **open source, reglas mandan,
DeepSeek solo interpreta**.

## Sistemas revisados
| Sistema | Licencia | Qué resuelve | Por qué no es la base |
|---|---|---|---|
| ZapFlow | MIT | CRM WhatsApp ventas: inbox, Kanban, Pix, agentes IA | Genérico comercial, proyecto muy nuevo (dic-2026), interfaz en portugués, agentes IA que deciden; rechazado por el usuario |
| Evo CRM Community | Apache 2.0 + condiciones | CRM + agentes IA + WhatsApp, 6 servicios | Pesado para un centro chico, IA agéntica que decide, no modela competencias clínicas |
| Chatwoot | MIT (core) | Inbox omnicanal maduro incl. WhatsApp | Mesa de soporte, no agenda ni matching; IA Captain es de pago; Postgres+Redis, ~4 GB RAM |
| Easy!Appointments | GPL-3.0 | Agenda madura: servicios, profesionales, horarios, REST API, webhooks, sync Google Calendar | Solo agenda: sin WhatsApp, sin contención, sin matching por competencias, sin reglas precio/Tutor Shadow. PHP/MySQL |
| ClinicFlow (haneenemvabk) | — | Prometía dashboard clínico | Verificado por clonación: repo incompleto, sin src/ ni migraciones. Descartado |
| clinic-booking (goldhoang) | MIT | Citas clínicas Next.js/Prisma/Supabase, dashboards, API | Clínica genérica, depende de Supabase, sin WhatsApp/reglas/matching; proyecto chico |
| Evolution API | Apache 2.0 + condiciones | Transporte WhatsApp por QR/webhook | No es CRM ni agenda: es el canal. **Adoptado como canal** |
| Ari (este repo) | MIT | Reglas de contención/triage/precio, DeepSeek interpretativo, agenda, matching por competencias con aprobación humana, CRM/ficha, intake Meta | Es el núcleo diferenciador; ningún sistema existente modela el nicho |

## Recomendación: híbrido, no un monolito
1. **Evolution API** — canal WhatsApp oficial por QR.
2. **Ari (MIT, este repo)** — motor de reglas + DeepSeek solo interpretativo +
   matching + CRM/ficha. Es lo que ningún open source existente resuelve.
3. **Easy!Appointments (opcional, fase 2)** — cuando la agenda crezca a varios
   profesionales con horarios complejos, se conecta por su REST API como
   servicio separado (sin mezclar su código GPL en este repo MIT).
4. **Chatwoot (opcional, fase 3)** — solo si necesitan inbox humano
   multi-agente; hoy sería peso muerto.

Adoptar un CRM genérico obligaría a The Kids Voice a adaptarse al sistema,
justo lo contrario de lo conversado con el centro: el sistema se adapta a ellos.
