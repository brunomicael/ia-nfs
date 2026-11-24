# ai-settings Specification

## Purpose
Permitir que o gestor use a própria conta Anthropic do escritório, controlando chave, modelos e gasto, e saiba quando a IA não está funcionando.

## Requirements

### Requirement: Cadastro da chave do escritório
O gestor SHALL cadastrar a chave da Claude API em Configurações → Inteligência artificial, o sistema MUST testá-la antes de salvar e recusar chave inválida com mensagem clara, e a chave salva NUNCA MUST ser exibida novamente (somente os 4 últimos caracteres).

#### Scenario: Chave válida
- **WHEN** o gestor cola uma chave aceita pela Anthropic
- **THEN** a tela informa "chave válida", a chave vai ao cofre e a tela passa a mostrar apenas os 4 últimos caracteres

#### Scenario: Chave inválida
- **WHEN** a chave é recusada pela Anthropic
- **THEN** nada é salvo e a tela exibe o motivo

#### Scenario: Resposta da API
- **WHEN** `GET /settings/ai` é chamado
- **THEN** a resposta nunca contém a chave, apenas `key_last4` e se há chave configurada

### Requirement: Somente o gestor configura a IA
As rotas e telas de configuração de IA SHALL exigir papel `gestor`; `operador` MUST receber 403.

#### Scenario: Operador
- **WHEN** um operador acessa `PUT /settings/ai`
- **THEN** a resposta é 403 e nada é alterado

### Requirement: Modelos e limites configuráveis
O gestor SHALL configurar modelo primário, modelo de escalonamento e sua habilitação, limiar de confiança (0 a 1) e limite mensal de tokens (opcional), e o nome de modelo MUST NOT ser fixado no código.

#### Scenario: Trocar o modelo
- **WHEN** o gestor altera o modelo primário
- **THEN** as próximas análises usam o novo modelo

#### Scenario: Limiar inválido
- **WHEN** o limiar informado é 1,5
- **THEN** a alteração é recusada com erro de validação

### Requirement: IA não configurada
Sem chave configurada ou com chave recusada, o sistema SHALL NOT chamar a IA e MUST encaminhar toda solicitação a `needs_human` com o aviso "IA não configurada", mantendo o restante do sistema funcionando.

#### Scenario: Sem chave
- **WHEN** chega um pedido de cliente autorizado e não há chave
- **THEN** a solicitação vira `needs_human` com "IA não configurada" e nenhuma chamada externa é feita

### Requirement: Falhas da API e limite mensal
Erros 429 e 5xx SHALL ser retentados com recuo; persistindo, ou ao atingir o limite mensal de tokens, a solicitação MUST ir a `needs_human` e o painel exibir alerta ao gestor.

#### Scenario: API indisponível
- **WHEN** a API responde 5xx em todas as tentativas
- **THEN** a solicitação vai a `needs_human` com o motivo e o painel mostra o alerta

#### Scenario: Limite atingido
- **WHEN** o consumo do mês alcança `llm_monthly_token_cap`
- **THEN** novas solicitações vão a `needs_human` com "limite mensal atingido" sem chamar a API

### Requirement: Consumo do mês
O sistema SHALL expor, por modelo, os tokens de entrada e saída e o número de chamadas do mês corrente (UTC) em `GET /settings/ai/usage` e na tela de configurações.

#### Scenario: Consumo
- **WHEN** existem chamadas registradas no mês
- **THEN** a resposta soma tokens e chamadas por modelo, ignorando meses anteriores
