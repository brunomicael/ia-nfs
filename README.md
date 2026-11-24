# contabil-ai — MVP Agente Contábil WhatsApp

Especificação completa em [`CLAUDE.md`](CLAUDE.md). Mudanças planejadas com OpenSpec em `openspec/`.

## Setup local

Requisitos: Python 3.12, [uv](https://docs.astral.sh/uv/), Docker.

```bash
uv sync                                   # instala dependências (inclui dev)
cp .env.example .env                      # ajuste conforme necessário (nunca versionar o .env)
docker compose up -d postgres redis       # banco e fila para desenvolvimento/testes
uv run alembic upgrade head               # cria as tabelas (usa DATABASE_URL do .env)
```

### Stack completa em containers

```bash
docker compose up -d --build              # api, worker, postgres, redis
curl localhost:8000/health                # {"status":"ok","checks":{...}}
```

O container `api` aplica as migrações ao iniciar. Os containers `danfse` e `rtc-simples`
entram nas etapas 8 e 6b.

## Painel e cadastros (etapa 2)

```bash
SEED_PASSWORD='uma-senha' uv run python -m scripts.seed   # só com APP_ENV=dev; idempotente
```

O seed cria 1 escritório, 1 gestor (`gestor@demo.local`), 1 operador (`operador@demo.local`),
5 clientes com contatos e perfis de nota. Sem `SEED_PASSWORD`, uma senha aleatória é gerada e
exibida uma única vez (vale só para usuários recém-criados).

- Painel: `http://localhost:8000/panel/login` → Clientes (somente `gestor`).
- API JSON (cookie de sessão + cabeçalho `X-CSRF-Token`, obtido em `GET /session`):
  `/clients`, `/clients/{id}/contacts`, `/clients/{id}/invoice-profiles`.
- Cadastros são exclusivos do `gestor`; `operador` recebe 403. Sem sessão: 401 (API) ou redirecionamento ao login (painel).

## Variáveis de ambiente

Veja `.env.example`. Pontos importantes:

- `DATABASE_URL` é obrigatória; a aplicação não inicia sem ela.
- `SESSION_SECRET` assina o cookie de sessão; obrigatório fora de `APP_ENV=dev` (em dev é gerado a cada início).
- `NFSE_AMBIENTE` só aceita `producao_restrita`; qualquer outro valor (inclusive `producao`)
  bloqueia a inicialização.
- A chave da Claude API é do escritório e é cadastrada no painel (etapa 4), não no `.env`.

## Qualidade e testes

```bash
scripts/check.sh                          # ruff + mypy + pytest
uv run pytest tests/unit                  # só testes unitários (não precisam de serviços)
```

Os testes de integração usam o PostgreSQL e o Redis do Compose
(`TEST_ADMIN_DATABASE_URL` sobrescreve a conexão administrativa). Nenhum teste chama serviço externo.

## Migrações

```bash
uv run alembic revision --autogenerate -m "descricao"
uv run alembic upgrade head
uv run alembic downgrade base             # apenas em desenvolvimento
```

## Convenções

Código e commits em inglês; textos de interface em português. Dinheiro sempre `Decimal`.
Datas em UTC no banco.
