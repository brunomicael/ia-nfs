# data-persistence Specification

## Purpose
Fornecer o esquema relacional do MVP, preparado para multi-tenant, com migrações versionadas e invariantes de integridade exigidas pelas regras do produto.

## Requirements

### Requirement: Colunas padrão em todas as tabelas
Toda tabela do MVP SHALL possuir `id`, `tenant_id`, `created_at` e `updated_at`, com datas armazenadas em UTC.

#### Scenario: Registro criado
- **WHEN** uma linha é inserida em qualquer tabela
- **THEN** `created_at` e `updated_at` são preenchidos em UTC e `tenant_id` é obrigatório

### Requirement: Tabelas do modelo de dados do MVP
O sistema SHALL criar, por migração Alembic, todas as tabelas da seção 7 do CLAUDE.md: `tenants`, `tenant_settings`, `llm_calls`, `users`, `clients`, `client_contacts`, `invoice_profiles`, `client_credentials`, `conversations`, `messages`, `service_requests`, `nfse_drafts`, `tax_calculations`, `documents`, `approvals` e `audit_logs`.

#### Scenario: Migração em banco vazio
- **WHEN** `alembic upgrade head` é executado em um banco vazio
- **THEN** todas as tabelas listadas existem

#### Scenario: Migração reversível
- **WHEN** `alembic downgrade base` é executado após o upgrade
- **THEN** o banco volta ao estado vazio sem erro

### Requirement: Idempotência de mensagens
O sistema MUST garantir unicidade de `messages.wa_message_id`.

#### Scenario: Mensagem duplicada
- **WHEN** duas mensagens com o mesmo `wa_message_id` são inseridas
- **THEN** a segunda inserção é rejeitada pelo banco

### Requirement: Telefone em formato E.164
O sistema SHALL normalizar telefones para E.164 (`+5531999999999`) na entrada e MUST rejeitar valores que não possam ser normalizados.

#### Scenario: Telefone com máscara
- **WHEN** o valor `(31) 99999-9999` é normalizado
- **THEN** o resultado é `+5531999999999`

#### Scenario: Telefone inválido
- **WHEN** o valor `abc` é normalizado
- **THEN** a normalização falha com erro de validação

### Requirement: Valores monetários exatos
Colunas monetárias SHALL usar tipo numérico decimal exato, e o código MUST NOT usar `float` para valores em reais.

#### Scenario: Valor com centavos
- **WHEN** o valor `1500.10` é gravado em `nfse_drafts.valor` e relido
- **THEN** o valor lido é exatamente `Decimal("1500.10")`

### Requirement: Valores controlados por domínio
Campos com conjunto fechado de valores (`users.papel`, `clients.opcao_ibs_cbs`, `approvals.acao`, `documents.tipo`, `tax_calculations.status`, `messages.direcao`) MUST rejeitar valores fora do conjunto definido no CLAUDE.md.

#### Scenario: Papel inválido
- **WHEN** um usuário é inserido com `papel = "admin"`
- **THEN** o banco ou a camada de modelo rejeita a inserção

### Requirement: Estado de entrega das mensagens
A tabela `messages` SHALL guardar o último estado de entrega (`sent`, `delivered`, `read` ou `failed`) e o instante da atualização, e MUST rejeitar valores fora desse conjunto.

#### Scenario: Estado inválido
- **WHEN** uma mensagem é gravada com estado de entrega `desconhecido`
- **THEN** o banco rejeita a gravação

### Requirement: Sequência de numeração da DPS
O banco SHALL manter, por escritório e cliente, a série e o último número de DPS alocado, com unicidade de (cliente, série), e o rascunho MUST guardar a série e o número da DPS do seu pedido.

#### Scenario: Primeira alocação
- **WHEN** um cliente sem sequência gera sua primeira DPS
- **THEN** é criada a sequência e o número alocado é 1

#### Scenario: Sequência duplicada
- **WHEN** se tenta criar uma segunda sequência para o mesmo cliente e série
- **THEN** o banco rejeita a inserção

### Requirement: Registro das emissões
O banco SHALL guardar, por tentativa de emissão, a solicitação, a versão do rascunho, o identificador da DPS, a situação (`sending`, `authorized`, `rejected`, `unavailable`, `blocked`), o número de tentativas, a chave de acesso, o status HTTP e os erros retornados, e MUST rejeitar situação fora desse conjunto.

#### Scenario: Situação inválida
- **WHEN** uma emissão é gravada com situação `quase`
- **THEN** o banco rejeita a gravação

#### Scenario: Rejeição registrada
- **WHEN** a API rejeita uma DPS
- **THEN** a emissão guarda os códigos e as descrições recebidos
