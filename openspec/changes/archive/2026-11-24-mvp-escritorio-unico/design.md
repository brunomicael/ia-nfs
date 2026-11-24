# Design

## Context

Estado atual (etapas 1 e 2 no código): `tenant_id` em todas as tabelas; serviços e auditoria usam `user.tenant_id`; `scripts/seed.py` cria o escritório demo diretamente; `tenant_settings` existe mas nada o popula. Ver `proposal.md` para a motivação e CLAUDE.md seções 3 e 7.

## Goals / Non-Goals

**Goals:** um caminho único e testável para existir/descobrir o escritório; bootstrap reproduzível; zero mudança de esquema.

**Non-Goals:** remover `tenant_id`, suporte a vários escritórios, telas de administração de escritório.

## Decisions

- **Manter `tenant_id`** (decisão do responsável): custo de mantê-lo é baixo e evita refatorar 16 tabelas, serviços e testes; a evolução para vários escritórios fica aberta.
- **Resolução central em `core/tenancy.py`:** `get_office(session)` consulta `tenants`; 0 linhas → `OfficeNotConfiguredError`, >1 → `MultipleOfficesError`. Sem cache global de ID (o custo da consulta é irrelevante e evita estado obsoleto em testes). Contextos com usuário continuam usando `user.tenant_id`; contextos sem usuário (webhook, worker, IA) usam `get_office`.
- **Sem restrição no banco para "1 escritório":** um índice único constante impediria os testes de isolamento entre escritórios, que continuam valiosos para proteger os filtros por `tenant_id`. A garantia fica no bootstrap e em `get_office`.
- **Bootstrap em `scripts/bootstrap_office.py` com função pura `bootstrap_office(session, settings, password)`** reutilizada pelo seed e pelos testes. Idempotência: procura escritório por CNPJ; se existir outro com CNPJ diferente, aborta. Gestor identificado por e-mail em minúsculas; senha só é definida na criação.
- **Variáveis `OFFICE_*` em `Settings`, todas opcionais:** sem elas o bootstrap é ignorado (permite subir a stack vazia). `OFFICE_CNPJ` validado por `normalize_cnpj`.
- **`tenant_settings` populado no bootstrap** com `LLM_*_DEFAULT`; a chave da IA continua sendo cadastrada no painel (etapa 4).
- **Container `api`:** comando passa a `alembic upgrade head && python -m scripts.bootstrap_office && uvicorn ...`; o bootstrap sai com código 0 quando `OFFICE_*` não está definido.
- **`SEED_CONTACT_PHONE`:** permite o teste real via WhatsApp sem editar dados na mão; normalizado por `normalize_phone`.
- **Health:** verificação do escritório lida via o mesmo `get_office`, traduzida para `ok`/`not_configured`.

## Risks / Trade-offs

- [Dois escritórios criados por fora do bootstrap] → `get_office` falha de forma explícita e testada, em vez de escolher um silenciosamente.
- [Senha gerada exibida no terminal] → exibida uma vez, só em criação; documentado que o ambiente é de teste.
- [Bootstrap no startup do container esconder erro de configuração] → falha com código ≠ 0 em CNPJ inválido ou escritório divergente, e o container não sobe.

## Migration Plan

Sem migração de esquema. Bancos já semeados na etapa 2 (escritório demo com CNPJ próprio) continuam válidos; para trocar de escritório, recriar o banco de desenvolvimento (`docker compose down -v`).

## Open Questions

- Nenhuma que altere specs ou tarefas.
