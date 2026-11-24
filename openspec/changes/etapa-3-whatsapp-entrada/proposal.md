# Proposal

## Why

O sistema ainda não recebe nada do WhatsApp. A **Etapa 3 — WhatsApp entrada** (CLAUDE.md, seção 14; F1 e F2) conecta o número do escritório ao sistema: mensagens dos clientes passam a ser recebidas com segurança, gravadas sem duplicidade, associadas ao cliente certo e transformadas em solicitações na fila de trabalho, preparando a IA (etapa 4). Tudo isso **sem nunca responder ao cliente** (regra inviolável 1).

## What Changes

- Webhook `GET /webhooks/whatsapp` (verificação com `hub.verify_token`) e `POST /webhooks/whatsapp` (eventos), com validação de `X-Hub-Signature-256` pelo App Secret (inválida → 401, nada processado).
- Parser puro dos eventos da Cloud API (mensagens e status), testado com payloads reais de exemplo em `tests/fixtures/whatsapp/`.
- Gravação de `conversations` e `messages` com idempotência (Redis como atalho, restrição única do banco como fonte da verdade) e enfileiramento do processamento no worker (RQ), com resposta 200 rápida.
- Job do worker que **identifica o cliente pelo telefone** e cria a `service_request`:
  - cliente autorizado → solicitação `received` (a IA a processará na etapa 4);
  - telefone desconhecido → `needs_human` / `unknown_sender`;
  - contato não autorizado ou cliente inativo → `needs_human`;
  - mídia (imagem, documento, áudio) → armazenada como mensagem e `needs_human` (interpretação só na etapa 4 em diante).
- Eventos de status (`sent`, `delivered`, `read`, `failed`) atualizam o estado de entrega da mensagem de saída correspondente; nunca criam solicitação.
- Correspondência de telefone tolerante ao 9º dígito de celulares brasileiros (a Meta pode enviar o número sem ele).
- Migração `0003`: colunas de status de entrega em `messages`.
- Auditoria de recebimento de mensagem e de criação de solicitação.

**Fora do escopo:** qualquer envio ao WhatsApp (etapa 9; nenhuma resposta, nem de cortesia), IA e agrupamento de mensagens em sequência (etapa 4), download de mídia e transcrição de áudio (etapa 4), máquina de estados e telas da fila (etapa 5), notificação ao gestor, mensagens de grupo e reações.

Funcionalidades: F1 e F2.

## Capabilities

### New Capabilities
- `whatsapp-webhook`: verificação, autenticação de origem, recebimento idempotente e resposta rápida do webhook, incluindo eventos de status.
- `inbound-processing`: identificação do cliente pelo telefone e registro da solicitação a partir de cada mensagem recebida, sem resposta ao remetente.

### Modified Capabilities
- `data-persistence`: `messages` passa a guardar o estado de entrega das mensagens de saída.

## Impact

- Novos: `modules/whatsapp/` (parser, signature, ingestion, queue), `apps/api/routers/whatsapp.py`, `apps/worker/jobs.py`, migração `0003`, fixtures.
- Alterados: `apps/api/main.py`, `apps/worker/main.py`, `database/models/tables.py`, `README.md`, `.env.example` (sem variáveis novas obrigatórias), `CLAUDE.md`.
- Exige configurar `WHATSAPP_APP_SECRET` e `WHATSAPP_VERIFY_TOKEN`; para teste real, uma URL pública apontando para a API.
