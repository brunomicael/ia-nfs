# Design

## Context

Estado após a etapa 1: modelos `User`, `Client`, `ClientContact`, `InvoiceProfile`, `AuditLog` já existem; `normalize_phone` pronto; API só tem `/health`. Ver `proposal.md` (motivação) e CLAUDE.md seções 11 e 12.

## Goals / Non-Goals

**Goals:** autenticação simples e segura; CRUD com validação no domínio puro; painel mínimo funcional; isolamento por `tenant_id`.

**Non-Goals:** fila de revisão, cadastro de usuários pela interface, SPA, internacionalização além do português.

## Decisions

- **Sessão: `SessionMiddleware` do Starlette** (cookie assinado com `SESSION_SECRET`, `HttpOnly`, `SameSite=Lax`, `https_only` fora de `dev`). Guarda só `user_id` e `csrf`. Alternativa: sessões em Redis; descartada por ora (um escritório, sem necessidade de revogação central).
- **Senhas: `argon2-cffi` (`PasswordHasher`).** Verificação com resposta uniforme; para e-mail inexistente, verifica contra um hash fictício para evitar diferença de tempo.
- **CSRF: token por sessão** conferido em todo POST de formulário do painel. A API JSON não usa formulários, mas, como também usa cookie, exige o cabeçalho `X-CSRF-Token` nas escritas.
- **Camadas:** `modules/clients/validation.py` (funções puras: CNPJ, UF, IBGE, alíquota), `modules/clients/schemas.py` (Pydantic), `modules/clients/service.py` (regras, unicidade, auditoria; recebe `Session` e o usuário). Routers JSON e rotas do painel chamam o mesmo serviço, sem duplicar regra.
- **Auditoria:** `core/audit` com `record(session, actor, acao, entidade, entidade_id, detalhes)`; detalhes sem dados sensíveis (sem senha; CNPJ mascarado).
- **Autorização:** dependências `current_user` e `require_gestor` em `core/security`.
- **Unicidade:** índices únicos `(tenant_id, cnpj)` em `clients` e `(tenant_id, telefone_e164)` em `client_contacts` (migração `0002`); o serviço traduz `IntegrityError` em 409.
- **Alíquota:** `aliquota_iss` em percentual (0–5), `Decimal`.
- **Desativação:** `clients.situacao = inativo`, `invoice_profiles.ativo = false`; contatos podem ser removidos (somente cadastro, sem histórico fiscal).
- **Painel:** Jinja2 + HTMX, templates em `apps/panel/templates`, estilos mínimos locais (sem CDN).

## Risks / Trade-offs

- [Cookie de sessão assinado não é revogável] → aceitável no MVP; troca de `SESSION_SECRET` invalida todas as sessões.
- [Dois pontos de entrada (JSON e painel) divergirem] → ambos usam o serviço único e há testes nos dois.
- [Telefone único por escritório impede o mesmo contato em dois clientes] → decisão deliberada para identificação inequívoca (F2).

## Migration Plan

`alembic upgrade head` aplica a `0002`; se já houver duplicatas em desenvolvimento, limpar antes. Rollback: `alembic downgrade -1`.
