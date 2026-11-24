# credential-store Specification

## Purpose
Guardar segredos (chave da IA agora, certificados depois) criptografados e fora do banco de dados, acessíveis apenas por referência.

## Requirements

### Requirement: Segredos fora do banco e criptografados
O sistema SHALL armazenar cada segredo criptografado em um cofre separado do PostgreSQL, endereçado por uma referência opaca, e o banco MUST guardar somente essa referência.

#### Scenario: Gravar e ler
- **WHEN** um segredo é gravado e depois lido pela referência
- **THEN** o valor lido é idêntico ao gravado e o arquivo do cofre não contém o segredo em texto

#### Scenario: Banco sem segredo
- **WHEN** a chave da IA é salva para o escritório
- **THEN** `tenant_settings` contém apenas a referência e os 4 últimos caracteres

### Requirement: Chave mestra obrigatória
O cofre MUST exigir `CREDENTIAL_MASTER_KEY` válida para gravar ou ler segredos e SHALL falhar com erro claro, sem criar arquivos, quando ela estiver ausente ou malformada.

#### Scenario: Sem chave mestra
- **WHEN** se tenta gravar um segredo sem `CREDENTIAL_MASTER_KEY`
- **THEN** a operação falha com mensagem que nomeia a variável e nada é gravado

#### Scenario: Chave mestra trocada
- **WHEN** um segredo gravado com uma chave é lido com outra
- **THEN** a leitura falha sem devolver conteúdo parcial

### Requirement: Remoção e substituição
O cofre SHALL permitir substituir e remover segredos por referência, e MUST NOT registrar valores de segredos em log.

#### Scenario: Substituir a chave
- **WHEN** um novo segredo é gravado na mesma referência
- **THEN** leituras seguintes devolvem o novo valor

#### Scenario: Remover
- **WHEN** a referência é removida
- **THEN** a leitura seguinte informa que o segredo não existe
