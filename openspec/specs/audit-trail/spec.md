# audit-trail Specification

## Purpose
Garantir, de forma verificável, que toda ação relevante do sistema deixa um registro em `audit_logs` com autor, horário e resultado, sem nunca gravar segredos nem conteúdo sensível.

## Requirements

### Requirement: Toda transição de estado é auditada
O sistema SHALL gerar exatamente uma entrada `state_transition` por tentativa de transição de uma solicitação, com origem, destino, autor e resultado, inclusive para tentativas recusadas.

#### Scenario: Todas as combinações de estados
- **WHEN** cada par (origem, destino) da tabela de estados é tentado
- **THEN** existe uma entrada `state_transition` por tentativa, `ok` se permitida e `invalid_transition` se não

### Requirement: Chamadas ao LLM auditadas
Cada chamada ao provedor de IA SHALL gerar uma linha em `llm_calls` e uma entrada de auditoria do ator `llm`, na proporção de uma para uma.

#### Scenario: Pedido analisado
- **WHEN** a IA analisa uma mensagem
- **THEN** o número de entradas `llm_call` iguala o de linhas em `llm_calls` do pedido

### Requirement: Aprovações, emissão, DANFSe e envio auditados
Toda aprovação criada, tentativa de emissão, geração de DANFSe e envio ao cliente (enviado, falho ou recusado) SHALL ter entrada de auditoria com o autor, vinculada à solicitação.

#### Scenario: Caminho completo
- **WHEN** um pedido percorre aprovação, emissão, DANFSe e envio
- **THEN** cada `approvals`, `documents` de saída da emissão/DANFSe e mensagem de saída tem uma entrada correspondente

### Requirement: Registros sem segredos nem conteúdo
Entradas de `audit_logs` MUST NOT conter chave da Claude API, senha ou conteúdo de certificado, token da Meta, corpo de mensagens, conteúdo de XML ou PDF, nem CPF/CNPJ completo de tomador.

#### Scenario: Marcadores plantados
- **WHEN** o roteiro completo roda com segredos e textos de marcador conhecidos
- **THEN** nenhum `detalhes` de `audit_logs` contém esses marcadores

### Requirement: Linha do tempo reflete a auditoria
O detalhe da solicitação SHALL exibir, em ordem cronológica e com autor, os eventos de auditoria do pedido, sem exibir eventos de outro escritório.

#### Scenario: Pedido concluído
- **WHEN** o gestor abre um pedido enviado
- **THEN** vê recebimento, IA, aprovação, emissão, DANFSe e envio com autor e horário
