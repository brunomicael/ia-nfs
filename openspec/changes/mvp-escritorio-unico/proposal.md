# Proposal

## Why

O MVP será validado com **um único escritório contábil de teste** (CLAUDE.md, seção 3). Hoje o código trata o escritório como "o tenant do usuário logado", e isso funciona no painel, mas não resolve contextos **sem usuário**: o webhook do WhatsApp (etapa 3), o worker e a IA (etapa 4) precisam saber a qual escritório pertencem as mensagens, e não existe forma oficial de criar e configurar esse escritório. Sem isso, as etapas 3 a 10 teriam de decidir o tenant cada uma a seu modo.

Esta mudança fixa o modelo operacional "um escritório, `tenant_id` preservado" antes das etapas seguintes.

## What Changes

- Novo conceito de **escritório único**: `core/tenancy.py` resolve o escritório do sistema (`get_office`) para qualquer contexto, com ou sem usuário, e falha com erro claro se não existir ou se houver mais de um.
- **Bootstrap do escritório** idempotente (`scripts/bootstrap_office.py`): cria o escritório, as configurações do escritório (`tenant_settings`, com os padrões de IA do `.env`) e o primeiro gestor, a partir de variáveis `OFFICE_*`. Recusa criar um segundo escritório.
- `scripts/seed.py` passa a usar o bootstrap (um só escritório demo) e aceita `SEED_CONTACT_PHONE` para que o primeiro cliente receba o WhatsApp real do testador.
- O container `api` executa o bootstrap ao iniciar (ignorado se `OFFICE_*` não estiver definido).
- Painel mostra o nome do escritório; `/health` informa se o escritório foi configurado.
- Documentação (`CLAUDE.md`, `README.md`, `.env.example`) atualizada para o cenário de escritório único de teste.
- O modelo de dados **não muda**: `tenant_id` continua em todas as tabelas e os filtros por escritório permanecem.

**Fora do escopo:** remover `tenant_id`, múltiplos escritórios, onboarding/billing, as etapas 3 a 10 (cada uma segue como mudança própria), cadastro de usuários pela interface.

Funcionalidades: base transversal para F1 a F10; sem F-item entregue diretamente.

## Capabilities

### New Capabilities
- `office-setup`: existência, criação idempotente, configuração inicial e resolução do único escritório do sistema.

### Modified Capabilities
- `health-monitoring`: `/health` passa a informar o estado do escritório.

## Impact

- Novos: `core/tenancy.py`, `scripts/bootstrap_office.py`; alterados: `core/config.py`, `scripts/seed.py`, `apps/api/main.py`, `apps/api/routers/health.py`, templates do painel, `docker-compose.yml`, `.env.example`, `README.md`, `CLAUDE.md`.
- Nenhuma migração de banco. Sem alteração nas specs de `client-registry` e `panel-authentication`.
- Pré-requisito: a mudança `etapa-2-cadastros-painel` já está implementada no código; convém arquivá-la antes desta para manter as specs principais em dia.
