# Design

## Context

Projeto greenfield; a especificação completa está em `CLAUDE.md` (seções 4, 6, 7, 14, 16). Ver `proposal.md` para a motivação. Restrições relevantes: Python 3.12, PostgreSQL 16, Redis, Docker Compose, painel Jinja2/HTMX nas etapas seguintes, e regras invioláveis (seção 2) que já impactam a fundação (ambiente de produção proibido, `Decimal`, `tenant_id`).

## Goals / Non-Goals

**Goals:**
- Esqueleto executável com `docker compose up` (api, worker, postgres, redis) e `/health` funcional.
- Esquema completo da seção 7, para que as etapas seguintes não precisem de reestruturação.
- Portão de qualidade local (ruff + mypy + pytest) verde antes de avançar.

**Non-Goals:**
- Nenhuma lógica de negócio, autenticação ou integração externa real.
- Containers `danfse` e `rtc-simples` e os submódulos `government/`.
- CI hospedado (apenas comando local).

## Decisions

- **Gerenciador de dependências: `uv` com `pyproject.toml`.** Rápido e reprodutível (`uv.lock`). Alternativa: pip + requirements; descartada por não travar versões transitivas.
- **Configuração: `pydantic-settings`.** Tipagem e validação na inicialização; o validador de `NFSE_AMBIENTE` (aceita só `producao_restrita`) vive aqui. Segredos como `SecretStr` para mascarar em logs.
- **ORM síncrono vs. assíncrono: SQLAlchemy 2 com driver `psycopg` (v3), sessões síncronas no worker e assíncronas na API.** O CLAUDE.md fixa `postgresql+psycopg`; ambas as formas são suportadas pelo mesmo driver. Alternativa: tudo assíncrono; descartada por complicar jobs RQ.
- **Fila: RQ.** Mais simples que `arq` para um worker síncrono e 1 escritório; a interface de enfileiramento fica isolada para trocar depois.
- **Base declarativa com mixin** (`id`, `tenant_id`, `created_at`, `updated_at`) aplicado a todos os modelos, garantindo a regra "todas as tabelas" em um só lugar. `id` como UUID; `tenant_id` com FK para `tenants` (em `tenants`, referência a si mesmo via `id`).
- **Domínios fechados com `CHECK` constraints** (via `Enum` não nativo) em vez de tipos ENUM do PostgreSQL, para facilitar migrações ao adicionar valores.
- **Dinheiro: `Numeric(14,2)`** mapeado para `Decimal`; teste de ida e volta.
- **Telefone E.164: biblioteca `phonenumbers`** com região padrão `BR`, exposta como função pura em `modules/clients`.
- **Segredos nunca no banco:** `tenant_settings.llm_api_key_ref` e `client_credentials.referencia_segredo` são apenas strings de referência; a interface `CredentialStore` fica para a etapa 7.
- **`/health`:** verifica banco (`SELECT 1`) e Redis (`PING`) com timeout curto (2 s); `danfse`/`rtc_simples` retornam `not_configured` se a URL estiver vazia. Mensagens de erro genéricas, sem DSN.
- **Testes:** pytest com Postgres e Redis do compose (ou testcontainers); nenhum serviço externo real.

## Risks / Trade-offs

- [Esquema completo antecipado pode mudar nas etapas seguintes] → migrações incrementais do Alembic; nenhum dado de produção existe ainda.
- [UUID como PK dificulta leitura em depuração] → aceitável; ganho em não expor sequência e facilitar multi-tenant.
- [Sessões síncronas e assíncronas duplicam configuração] → centralizar numa fábrica em `database/`.
- [`NFSE_AMBIENTE` só validado na inicialização] → teste que falha se qualquer URL de produção aparecer no código (grep no teste).

## Migration Plan

1. `docker compose up postgres redis`.
2. `alembic upgrade head`.
3. Subir `api` e `worker`; conferir `/health`.
Rollback: `alembic downgrade base` (apenas dev; não há dados reais).

## Open Questions

- Versão exata do `uv`/Python da imagem base (definir ao criar o Dockerfile; não altera specs).
