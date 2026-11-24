# Tasks

## 1. Estrutura e dependências

- [x] 1.1 Criar a árvore de diretórios da seção 6 do CLAUDE.md (com `__init__.py`) e verificar com `find` que `apps/`, `core/`, `modules/`, `database/`, `resources/`, `scripts/`, `tests/{unit,integration,fixtures}` existem
- [x] 1.2 Criar `pyproject.toml` (Python 3.12; FastAPI, Uvicorn, SQLAlchemy 2, Alembic, psycopg, Pydantic v2, pydantic-settings, redis, rq, httpx, phonenumbers; dev: ruff, mypy, pytest, pytest-asyncio, respx) e verificar que `uv sync` conclui sem erro
- [x] 1.3 Criar `.gitignore` (inclui `.env`, certificados, `__pycache__`) e inicializar o Git; verificar que `git status` não lista `.env`

## 2. Configuração

- [x] 2.1 Criar `.env.example` conforme seção 16 e verificar que todas as chaves do CLAUDE.md estão presentes
- [x] 2.2 Implementar `Settings` (pydantic-settings) com `SecretStr` para segredos; teste unitário cobre variável obrigatória ausente e configuração válida
- [x] 2.3 Implementar validação que rejeita `NFSE_AMBIENTE` ≠ `producao_restrita`; teste unitário com `producao` falhando e `producao_restrita` passando
- [x] 2.4 Teste que varre o código-fonte e falha se encontrar URL de produção da NFS-e; teste de log da configuração garante segredos mascarados

## 3. Banco de dados e migrações

- [x] 3.1 Criar base declarativa com mixin (`id` UUID, `tenant_id`, `created_at`, `updated_at` em UTC) e fábrica de sessões; teste de integração insere uma linha e confere os campos
- [x] 3.2 Implementar os modelos da seção 7 (16 tabelas) com `CHECK` para domínios fechados e `Numeric(14,2)` para valores; teste rejeita `papel="admin"` e confere ida e volta de `Decimal("1500.10")`
- [x] 3.3 Configurar Alembic e gerar a migração inicial; teste de integração roda `upgrade head` e `downgrade base` em banco vazio
- [x] 3.4 Garantir `UNIQUE` em `messages.wa_message_id`; teste de integração confirma que a segunda inserção igual falha
- [x] 3.5 Implementar normalização E.164 (`phonenumbers`, região `BR`); testes unitários para `(31) 99999-9999` → `+5531999999999` e entrada inválida levantando erro

## 4. API, worker e Compose

- [x] 4.1 Criar app FastAPI (`apps/api/main.py`) com `GET /health` (banco, Redis, `danfse`/`rtc_simples` como `not_configured`); testes cobrem 200 com dependências ativas e 503 com banco fora, sem vazar DSN
- [x] 4.2 Criar worker RQ mínimo (`apps/worker`) que conecta ao Redis; verificar que sobe e fica ocioso nos logs
- [x] 4.3 Criar Dockerfile e `docker-compose.yml` (api, worker, postgres 16, redis, healthchecks); verificar `docker compose up -d` e `curl localhost:8000/health` retornando 200
- [x] 4.4 Documentar em `README.md` o setup local (variáveis, compose, migrações, testes) e verificar executando os comandos documentados do zero

## 5. Qualidade e verificação final

- [x] 5.1 Configurar ruff, mypy (strict nos pacotes `core`, `modules`, `database`) e pytest; criar script `scripts/check.sh` que roda os três e verificar saída verde
- [x] 5.2 Verificar as regras invioláveis tocadas por esta etapa: produção da NFS-e rejeitada (2.3), `Decimal` sem `float` (3.2), segredos fora do banco/log (2.4), `tenant_id` em todas as tabelas (3.1); confirmar com `scripts/check.sh` e `openspec validate etapa-1-fundacao`
- [x] 5.3 Fazer o commit inicial da fundação em inglês, com a suíte completa passando

## Workflow follow-up

- Arquivar a mudança (`/opsx:archive`) após a revisão.
