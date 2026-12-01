# Spec Delta

## MODIFIED Requirements

### Requirement: Rejeição do ambiente de produção da NFS-e
O sistema MUST rejeitar na inicialização `NFSE_AMBIENTE=producao` quando `NFSE_PRODUCAO_HABILITADA` não for `true`, e qualquer valor diferente de `producao_restrita` e `producao` SHALL ser rejeitado. A URL de produção MUST NOT ser literal no código; vem somente de configuração.

#### Scenario: Ambiente de produção informado
- **WHEN** `NFSE_AMBIENTE=producao` e `NFSE_PRODUCAO_HABILITADA` não é `true`
- **THEN** a inicialização é abortada com erro explícito e nenhum serviço é iniciado

#### Scenario: Produção habilitada
- **WHEN** `NFSE_AMBIENTE=producao` e `NFSE_PRODUCAO_HABILITADA=true`
- **THEN** a aplicação inicia e a emissão em produção continua sujeita às travas por cliente

#### Scenario: Ambiente restrito informado
- **WHEN** `NFSE_AMBIENTE=producao_restrita`
- **THEN** a aplicação inicia normalmente

#### Scenario: Valor desconhecido
- **WHEN** `NFSE_AMBIENTE` tem outro valor
- **THEN** a inicialização é abortada
