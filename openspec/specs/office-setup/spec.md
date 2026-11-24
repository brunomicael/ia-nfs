# office-setup Specification

## Purpose
Garantir que o sistema opere com exatamente um escritório contábil, criado e configurado de forma reproduzível, e resolvível por qualquer parte do sistema, inclusive sem usuário logado.

## Requirements

### Requirement: Escritório único
O sistema SHALL operar com um único escritório (`tenants`), e qualquer parte do sistema, com ou sem usuário autenticado, MUST obter o escritório por uma única função de resolução.

#### Scenario: Resolução sem usuário
- **WHEN** um processo sem sessão (webhook ou worker) solicita o escritório e existe exatamente um
- **THEN** o escritório é devolvido

#### Scenario: Nenhum escritório
- **WHEN** não existe escritório cadastrado
- **THEN** a resolução falha com erro que orienta executar o bootstrap

#### Scenario: Mais de um escritório
- **WHEN** existem dois ou mais escritórios
- **THEN** a resolução falha com erro explícito de configuração inválida

### Requirement: Bootstrap idempotente do escritório
O sistema SHALL fornecer um comando de bootstrap que cria o escritório, suas configurações e o primeiro gestor a partir de `OFFICE_NAME`, `OFFICE_CNPJ`, `OFFICE_GESTOR_NAME` e `OFFICE_GESTOR_EMAIL`, e MUST poder ser executado repetidamente sem duplicar nem sobrescrever dados.

#### Scenario: Primeira execução
- **WHEN** o bootstrap roda em um banco sem escritório
- **THEN** são criados 1 escritório, 1 registro de configurações e 1 gestor com senha em hash Argon2

#### Scenario: Execução repetida
- **WHEN** o bootstrap roda novamente com as mesmas variáveis
- **THEN** nada é duplicado e a senha do gestor existente não é alterada

#### Scenario: Escritório diferente já existente
- **WHEN** já existe um escritório com CNPJ diferente de `OFFICE_CNPJ`
- **THEN** o bootstrap falha sem criar um segundo escritório

### Requirement: Validação dos dados do escritório
O sistema MUST validar `OFFICE_CNPJ` (14 dígitos com dígitos verificadores) e o e-mail do gestor antes de gravar qualquer dado.

#### Scenario: CNPJ inválido
- **WHEN** `OFFICE_CNPJ` tem dígitos verificadores incorretos
- **THEN** o bootstrap falha e nada é gravado

### Requirement: Senha inicial do gestor
A senha do primeiro gestor SHALL vir de `OFFICE_GESTOR_PASSWORD` ou, se ausente, ser gerada aleatoriamente e exibida uma única vez; MUST NOT ser gravada em log nem em texto no banco.

#### Scenario: Senha gerada
- **WHEN** o bootstrap cria o gestor sem `OFFICE_GESTOR_PASSWORD`
- **THEN** a senha é exibida uma única vez no terminal e apenas o hash é persistido

### Requirement: Configurações iniciais do escritório
O bootstrap SHALL criar `tenant_settings` com provedor e modelos de IA e limiar de confiança iguais aos valores padrão do `.env`, sem chave de API.

#### Scenario: Padrões de IA
- **WHEN** o bootstrap cria as configurações
- **THEN** `llm_provider`, `llm_model_primary`, `llm_model_fallback` e `llm_confidence_threshold` refletem as variáveis `LLM_*_DEFAULT` e nenhuma chave é gravada

### Requirement: Dados de teste do escritório único
`scripts/seed.py` SHALL reutilizar o bootstrap para criar clientes de teste no mesmo escritório, e MAY receber `SEED_CONTACT_PHONE` para atribuir ao primeiro cliente o telefone real do testador.

#### Scenario: Telefone real do testador
- **WHEN** o seed roda com `SEED_CONTACT_PHONE=(31) 98888-7777`
- **THEN** o primeiro cliente tem um contato autorizado `+5531988887777`

#### Scenario: Seed repetido
- **WHEN** o seed roda duas vezes
- **THEN** continua existindo um único escritório e nenhum registro duplicado
