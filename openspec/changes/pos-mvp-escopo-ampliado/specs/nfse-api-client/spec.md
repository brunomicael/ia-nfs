# Spec Delta

## MODIFIED Requirements

### Requirement: Somente Produção Restrita
O cliente SHALL usar a URL de `NFSE_BASE_URL` e MUST recusar host do domínio nacional que não corresponda ao ambiente efetivo: host de produção só com produção habilitada, e host de Produção Restrita nos demais casos. A URL de produção MUST NOT existir literal no código.

#### Scenario: Host de produção
- **WHEN** `NFSE_BASE_URL` aponta para produção e a habilitação está desligada
- **THEN** a inicialização falha com erro explícito

#### Scenario: Host de produção com habilitação
- **WHEN** `NFSE_BASE_URL` aponta para produção e `NFSE_PRODUCAO_HABILITADA=true`
- **THEN** o cliente é criado e só transmite para clientes habilitados

#### Scenario: Host restrito
- **WHEN** `NFSE_BASE_URL` aponta para o host de Produção Restrita
- **THEN** o cliente é criado normalmente
