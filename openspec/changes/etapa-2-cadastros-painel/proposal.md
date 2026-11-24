# Proposal

## Why

A Etapa 1 entregou a base (config, banco, `/health`). O gestor ainda não consegue entrar no sistema nem cadastrar clientes, contatos e modelos de nota, dados dos quais dependem a identificação do cliente (etapa 3), a IA (etapa 4) e a DPS (etapa 6). Esta é a **Etapa 2 — Cadastros + painel básico** (CLAUDE.md, seção 14), cobrindo F4 e a base de segurança da seção 11.

## What Changes

- Login no painel com e-mail e senha (hash Argon2), sessão segura por cookie assinado, logout e proteção CSRF.
- Papéis `gestor` e `operador`: cadastros são exclusivos do `gestor` (seção 12).
- CRUD de clientes, contatos (`client_contacts`) e perfis de nota (`invoice_profiles`), via API JSON (`/clients`, `/clients/{id}/contacts`, `/clients/{id}/invoice-profiles`) e telas do painel (Jinja2 + HTMX).
- Validações: CNPJ com dígitos verificadores, telefone E.164 normalizado, campos fiscais obrigatórios do perfil.
- Unicidade por escritório: CNPJ de cliente e telefone de contato (identificação inequívoca na etapa 3). Migração `0002`.
- Desativação em vez de exclusão para clientes e perfis (preserva histórico).
- Todas as operações de cadastro gravam `audit_logs` (regra 6).
- `scripts/seed.py`: 1 escritório, 1 gestor, 1 operador, 5 clientes e perfis de teste.
- Nova variável `SESSION_SECRET`.

**Fora do escopo:** fila de revisão e telas de solicitação (etapa 5), configuração da chave de IA (etapa 4), `CredentialStore` e `client_credentials` (etapa 7), cadastro de usuários pela interface (usuários vêm do seed), recuperação de senha, múltiplos tenants, exportar/apagar dados LGPD (etapa 10).

Funcionalidade coberta: F4 (e parte de F6, apenas o esqueleto autenticado do painel).

## Capabilities

### New Capabilities
- `panel-authentication`: login por e-mail/senha, sessão, logout, papéis e proteção CSRF do painel.
- `client-registry`: cadastro, validação e manutenção de clientes, contatos autorizados e perfis de nota.

### Modified Capabilities

## Impact

- Novas dependências: `argon2-cffi`, `jinja2`, `python-multipart`, `itsdangerous` (sessão assinada).
- Novas rotas em `apps/api` e `apps/panel`; migração `0002` (índices únicos); novo `SESSION_SECRET` em `.env.example`.
- Dados do `users` passam a ser lidos para autenticação; nenhum segredo de IA ou certificado é tocado.
