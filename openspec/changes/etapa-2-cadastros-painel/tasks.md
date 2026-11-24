# Tasks

## 1. Dependências, configuração e migração

- [x] 1.1 Adicionar `argon2-cffi`, `jinja2`, `python-multipart`, `itsdangerous` ao `pyproject.toml`, incluir `SESSION_SECRET` em `Settings` e `.env.example`; verificar `uv sync` e teste unitário da configuração
- [x] 1.2 Criar migração `0002` com únicos `(tenant_id, cnpj)` em `clients` e `(tenant_id, telefone_e164)` em `client_contacts`; teste de integração confirma a violação de unicidade e o `downgrade -1`

## 2. Domínio, auditoria e segurança

- [x] 2.1 Implementar `modules/clients/validation.py` (CNPJ com dígitos verificadores e normalização, UF, IBGE 7 dígitos, alíquota 0–5); testes unitários com casos válidos e inválidos
- [x] 2.2 Implementar `core/audit` (`record`) sem dados sensíveis; teste de integração confirma o registro gravado e o CNPJ mascarado
- [x] 2.3 Implementar `core/security` (hash/verificação Argon2 com resposta uniforme, dependências `current_user` e `require_gestor`, token CSRF); testes unitários de hash e de papéis

## 3. Autenticação e painel base

- [x] 3.1 Configurar `SessionMiddleware` (HttpOnly, SameSite=Lax, https_only fora de dev) e rotas `/panel/login`, `/panel/logout`, `/panel/`; testes cobrem login válido, inválido (mensagem genérica), logout e redirecionamento sem sessão
- [x] 3.2 Criar layout Jinja2 + HTMX com CSRF nos formulários e estilos locais; teste confirma POST sem token → 403

## 4. Serviço e API de cadastros

- [x] 4.1 Implementar schemas Pydantic e `modules/clients/service.py` para clientes (criar, listar, obter, editar, desativar) com isolamento por tenant, 409 em CNPJ duplicado e auditoria; testes de integração para cada cenário da spec
- [x] 4.2 Implementar contatos no serviço (E.164, único por escritório, `autorizado_a_solicitar`) com auditoria; testes de integração para máscara, duplicado e inválido
- [x] 4.3 Implementar perfis de nota no serviço (obrigatórios, alíquota 0–5, desativar) com auditoria; testes de integração para perfil completo, campo ausente e alíquota fora da faixa
- [x] 4.4 Expor routers JSON `/clients`, `/clients/{id}/contacts`, `/clients/{id}/invoice-profiles` exigindo `gestor`; testes: 401 sem sessão, 403 para operador, 404 entre escritórios, 201/422/409

## 5. Telas do painel e seed

- [x] 5.1 Criar telas de listar/criar/editar clientes, contatos e perfis com erros em português e dados preservados; testes de painel (formulário com CNPJ inválido reexibe erro)
- [x] 5.2 Implementar `scripts/seed.py` idempotente (1 escritório, 1 gestor, 1 operador, 5 clientes com CNPJ válido e perfis); teste executa o seed duas vezes sem duplicar
- [x] 5.3 Atualizar `README.md` (login, seed, rotas) e verificar executando `uv run python -m scripts.seed` e login com o gestor do seed

## 6. Verificação final

- [x] 6.1 Verificar as regras invioláveis tocadas: auditoria dos cadastros (regra 6), segredos fora de log (senha/`SESSION_SECRET`, regra 7), `Decimal` na alíquota; rodar `scripts/check.sh` e `openspec validate etapa-2-cadastros-painel --strict`
- [x] 6.2 Atualizar o status no `CLAUDE.md` (etapa 2 concluída) e fazer o commit em inglês com a suíte passando

## Workflow follow-up

- Arquivar a mudança (`/opsx:archive`) após a revisão.
