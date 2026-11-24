# Proposal

## Why

As mensagens já chegam e viram solicitações `received` (etapa 3), mas ninguém as interpreta. A **Etapa 4 — IA** (CLAUDE.md, seção 14; F3) faz o sistema entender o pedido do cliente (intenção, valor, serviço, tomador), escolher o perfil de nota **entre os cadastrados** e encaminhar tudo ao gestor, com a chave da Claude API do **próprio escritório** (BYOK) e sem nunca decidir código de serviço, alíquota ou tributo (regras invioláveis 4, 5 e 9).

## What Changes

- **Cofre de segredos** (`CredentialStore`): a chave da IA do escritório é guardada criptografada **fora do PostgreSQL**; o banco guarda só a referência e os 4 últimos caracteres. É a base que a etapa 7 reaproveita para o certificado A1.
- **Camada de IA**: interface `LLMProvider` com `AnthropicProvider` (saída estruturada validada por Pydantic) e um provedor falso para testes; registro de cada chamada em `llm_calls` (modelo, tokens, latência, status).
- **Pipeline de análise** no worker: agrupa mensagens em sequência do mesmo cliente (janela configurável), monta o contexto mínimo, chama a IA, valida, reconfere o valor com um parser determinístico, casa o perfil de nota por código e decide o destino da solicitação:
  - `awaiting_review` com rascunho de NFS-e **sem XML** (valor, perfil e descrição; a DPS chega na etapa 6 e o botão Aprovar só é habilitado com DPS válida);
  - `awaiting_info` quando falta o valor;
  - `needs_human` para intenção fora do escopo, baixa confiança, divergência de valor, serviço sem perfil, IA não configurada, erro da API ou limite mensal atingido.
- **Escalonamento** do modelo primário (Haiku) para o secundário (Sonnet), no máximo uma vez, desligável por escritório.
- **Privacidade (LGPD)**: CPF/CNPJ são mascarados antes de ir ao modelo; o documento do tomador vem de um parser de código com validação de dígitos.
- **Configurações → Inteligência artificial** (só `gestor`): colar a chave (testada antes de salvar e nunca exibida de novo), modelos, fallback, limite mensal de tokens, limiar de confiança e consumo do mês; alertas no painel.
- `GET/PUT /settings/ai` e `GET /settings/ai/usage`.
- **Suíte F3**: 30+ mensagens de exemplo com resultado esperado em `tests/fixtures/messages/` e um script manual de avaliação (meta: acerto de intenção ≥ 90%) que usa a chave de desenvolvimento.
- Interface `SpeechToText` declarada com implementação nula; **áudio continua `needs_human`** (decisão do responsável).

**Fora do escopo:** DPS, XSD e prévia de CBS/IBS (etapas 6 e 6b), máquina de estados central e telas da fila (etapa 5), envio ao cliente (etapa 9; o texto sugerido para `awaiting_info` fica para o painel da etapa 5), transcrição de áudio e download de mídia, leitura de imagens/PDF, provedores OpenAI/Ollama, *prompt caching* (só quando o volume justificar), notificação ao gestor.

Funcionalidade: F3 (e a base de F4/F10 para chamadas de IA auditadas).

## Capabilities

### New Capabilities
- `credential-store`: guarda de segredos criptografados fora do banco, por referência.
- `ai-extraction`: interpretação da mensagem, validações determinísticas, casamento de perfil, escalonamento e destino da solicitação.
- `ai-settings`: chave do escritório, modelos, limites, consumo e alertas.

### Modified Capabilities
- `inbound-processing`: agrupamento de mensagens em sequência e encaminhamento para análise da IA.

## Impact

- Novos: `core/security/credentials.py`, `core/ai/` (provedores, schemas, prompts, ferramentas), `modules/requests/analysis.py`, `modules/ai_settings/`, `apps/api/routers/settings_ai.py`, telas do painel, script manual de avaliação, fixtures.
- Alterados: `modules/requests/intake.py` (agrupamento e enfileiramento da análise), `apps/worker/jobs.py`, `apps/api/main.py`, `pyproject.toml` (`anthropic`, `cryptography`), `.env.example`, `docker-compose.yml` (volume de segredos), `README.md`, `CLAUDE.md`.
- Novas variáveis: `CREDENTIAL_MASTER_KEY`, `CREDENTIALS_DIR`, `AI_GROUP_WINDOW_SECONDS`, `LLM_MAX_TOKENS`.
- Sem migração de esquema: usa colunas já existentes (`llm_calls`, `tenant_settings`, `service_requests`, `nfse_drafts`).
- Custo de IA fica na conta Anthropic do escritório; a plataforma não revende tokens.
