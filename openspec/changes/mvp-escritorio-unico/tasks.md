# Tasks

## 1. Configuração e resolução do escritório

- [ ] 1.1 Adicionar `OFFICE_NAME`, `OFFICE_CNPJ`, `OFFICE_GESTOR_NAME`, `OFFICE_GESTOR_EMAIL`, `OFFICE_GESTOR_PASSWORD` (segredo) a `Settings` e `.env.example`, com `OFFICE_CNPJ` validado; testes unitários para CNPJ inválido e para configuração vazia aceita
- [ ] 1.2 Implementar `core/tenancy.py` (`get_office`, `OfficeNotConfiguredError`, `MultipleOfficesError`); testes de integração para 0, 1 e 2 escritórios, incluindo resolução sem usuário

## 2. Bootstrap do escritório

- [ ] 2.1 Implementar `bootstrap_office(session, settings, password)` (escritório, `tenant_settings` com padrões `LLM_*_DEFAULT` e gestor com hash Argon2), idempotente e recusando CNPJ diferente; testes para primeira execução, repetição sem alterar a senha, escritório divergente e CNPJ inválido sem gravação
- [ ] 2.2 Criar `scripts/bootstrap_office.py` (CLI): lê `Settings`, gera e exibe a senha uma única vez quando ausente, sai com código 0 sem `OFFICE_*` e ≠ 0 em erro; teste executa a função principal e confere que a senha gerada não é persistida em texto

## 3. Seed, API e painel

- [ ] 3.1 Refatorar `scripts/seed.py` para usar `bootstrap_office` (um só escritório) e aceitar `SEED_CONTACT_PHONE` no primeiro cliente; testes de idempotência e do telefone real normalizado
- [ ] 3.2 Incluir `office` em `/health` e exibir o nome do escritório no cabeçalho do painel; testes para `ok` e `not_configured` (status 200 nos dois casos) e para o nome no painel
- [ ] 3.3 Atualizar o comando do container `api` no `docker-compose.yml` para executar o bootstrap após as migrações e passar as variáveis `OFFICE_*`; verificar com `docker compose up -d --build` e `curl /health` retornando `office: ok`

## 4. Documentação e verificação final

- [ ] 4.1 Atualizar `CLAUDE.md` (seção 3: escritório único de teste e como o sistema o resolve; seção de estado atual e status), `README.md` (bootstrap, seed com telefone real) e `.env.example`; verificar executando os comandos documentados em banco limpo
- [ ] 4.2 Verificar as regras invioláveis tocadas (segredos fora de log e do banco, `tenant_id` preservado em todas as tabelas) e rodar `scripts/check.sh` e `openspec validate mvp-escritorio-unico --strict`; fazer o commit em inglês com a suíte passando

## Workflow follow-up

- Arquivar a etapa 2 e depois esta mudança (`/opsx:archive`) após a revisão.
