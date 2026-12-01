# Spec Delta

## Purpose
Permitir emissão de NFS-e em produção com travas que impedem emissão acidental e preservam a aprovação do gestor.

## ADDED Requirements

### Requirement: Produção desligada por padrão
A emissão em produção SHALL exigir `NFSE_PRODUCAO_HABILITADA=true` no ambiente. Sem ela, qualquer configuração de produção MUST ser rejeitada na inicialização.

#### Scenario: Sem habilitação
- **WHEN** `NFSE_AMBIENTE=producao` e a habilitação está ausente
- **THEN** a inicialização é abortada com erro explícito

### Requirement: Habilitação por cliente
Um cliente SHALL emitir em produção somente se o gestor o habilitou explicitamente (ação auditada). Cliente não habilitado MUST continuar emitindo apenas em Produção Restrita.

#### Scenario: Cliente não habilitado
- **WHEN** a emissão é aprovada para cliente sem habilitação de produção
- **THEN** a emissão não é transmitida a produção e o motivo é registrado

### Requirement: Confirmação reforçada
A aprovação de emissão em produção SHALL exigir que o gestor digite o CNPJ do cliente e MUST exigir pelo menos uma emissão bem-sucedida em Produção Restrita para esse cliente.

#### Scenario: Sem emissão restrita prévia
- **WHEN** o cliente nunca emitiu com sucesso em Produção Restrita
- **THEN** a aprovação para produção é recusada

### Requirement: Ambiente registrado
Cada DPS e emissão SHALL registrar o ambiente efetivo (`tpAmb`), e o ambiente MUST ser coerente entre DPS, URL e certificado.

#### Scenario: Incoerência
- **WHEN** a DPS está com `tpAmb=1` e a URL é de Produção Restrita
- **THEN** a transmissão é recusada
