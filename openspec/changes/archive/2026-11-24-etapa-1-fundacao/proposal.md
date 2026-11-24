# Proposal

## Why

O repositório está vazio. Todas as etapas seguintes (cadastros, WhatsApp, IA, DPS, emissão) dependem de uma base executável, de configuração segura por ambiente e do modelo de dados da seção 7 do CLAUDE.md. Esta é a **Etapa 1 — Fundação** (CLAUDE.md, seção 14) e precisa estar sólida antes de qualquer funcionalidade.

## What Changes

- Estrutura do repositório conforme seção 6 (pacotes `apps/`, `core/`, `modules/`, `database/`, `tests/`).
- `pyproject.toml` (Python 3.12) com FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, Redis, httpx e ferramentas ruff, mypy, pytest.
- `docker-compose.yml` com `api`, `worker`, `postgres` (16) e `redis`. Os containers `danfse` e `rtc-simples` ficam para as etapas 8 e 6b.
- Configuração via `.env` / variáveis de ambiente (`.env.example` da seção 16), com **rejeição de `NFSE_AMBIENTE=producao`** na inicialização.
- Modelos SQLAlchemy de todas as tabelas da seção 7 e migração Alembic inicial.
- Endpoint `GET /health` (API, banco, Redis; DANFSe e RTC reportados como "não configurado" até suas etapas).
- Worker mínimo que sobe, conecta ao Redis e fica ocioso (sem jobs reais).
- Comando local único de qualidade: ruff + mypy + pytest.

**Fora do escopo** (etapas posteriores): login e CRUD de cadastros (etapa 2), webhook WhatsApp (3), IA (4), máquina de estados (5), DPS/XSD (6), RTC (6b), emissão e `CredentialStore` (7), DANFSe (8), `send_to_client` (9), auditoria completa (10). Nenhuma regra de negócio é implementada aqui; as tabelas existem, mas nada as popula além de testes.

Funcionalidades F1–F11: nenhuma é entregue; esta etapa é pré-requisito de todas.

## Capabilities

### New Capabilities
- `app-configuration`: leitura tipada de configuração por ambiente e bloqueio de ambiente NFS-e de produção na inicialização.
- `health-monitoring`: endpoint `/health` que reporta a saúde da API e de suas dependências.
- `data-persistence`: esquema relacional multi-tenant do MVP, migrações versionadas e invariantes de integridade (idempotência de mensagens, telefone E.164).

### Modified Capabilities

## Impact

- Cria todo o esqueleto do código; nenhum código existente é alterado.
- Novas dependências: PostgreSQL 16, Redis, bibliotecas Python listadas acima.
- Define convenções reutilizadas por todas as etapas (datas em UTC, `Decimal` para dinheiro, `tenant_id` em todas as tabelas).
