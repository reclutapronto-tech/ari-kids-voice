# Avisos de terceros — Ari · The Kids Voice

Ari es software **open source bajo licencia MIT** (ver `LICENSE`).
Todo el software es open source y auto-hospedable. El cerebro conversacional
del proyecto es la API de DeepSeek (servicio externo, ver abajo).

| Componente | Rol | Licencia |
|---|---|---|
| Ari (este repo) | Agentes, CRM, agenda, matching | MIT |
| Python 3 | Runtime (solo biblioteca estándar) | PSF License |
| SQLite | Base de datos embebida | Dominio público |
| Evolution API | Conexión WhatsApp por QR / webhook | Apache 2.0 (con condiciones de marca y aviso de uso de Evolution Foundation) |
| Baileys | Protocolo WhatsApp Web (vía Evolution) | MIT |
| Ollama | Respaldo LLM local opcional | MIT |
| Modelo open-weights (ej. Qwen, Llama, Mistral) | Modelo servido por Ollama | Según el modelo elegido; revisar su licencia |
| Docker / Compose | Despliegue | Apache 2.0 |

## Aviso de uso de Evolution API
Este sistema utiliza **Evolution API** para la conexión con WhatsApp.
El aviso es visible para administradores en el pie del panel CRM y en este
documento, conforme a las condiciones adicionales de su licencia Apache 2.0.
No se modifica ni se retira el logo/copyright de la consola de Evolution.

## Servicios externos OPCIONALES (no forman parte del software)
- **DeepSeek API**: cerebro principal de Ari (decisión del proyecto). Sin
  clave, Ari degrada al planificador determinista con las mismas reglas.
- **Google Calendar**: destino opcional de las citas; sin credenciales, cada
  cita genera un archivo ICS estándar.
- **Meta Ads / WhatsApp**: canales de captación y mensajería del centro;
  sus términos son de Meta y no afectan la licencia de este código.
- Los datos de familias/niños son del centro que lo opera, nunca del proyecto.
