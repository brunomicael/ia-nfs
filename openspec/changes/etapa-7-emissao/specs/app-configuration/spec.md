# Spec Delta

## ADDED Requirements

### Requirement: URL da API restrita a Produção Restrita
`NFSE_BASE_URL`, quando informada, SHALL ser rejeitada na inicialização se o host pertencer ao domínio nacional da NFS-e sem ser de Produção Restrita, e a configuração MUST aceitar a URL vazia (emissão bloqueada) e hosts que não sejam do domínio nacional (testes).

#### Scenario: Produção
- **WHEN** a URL aponta para um host de produção do domínio nacional
- **THEN** a inicialização falha nomeando `NFSE_BASE_URL`

#### Scenario: Restrita
- **WHEN** a URL aponta para um host cujo nome contém `producaorestrita`
- **THEN** a inicialização segue normalmente

#### Scenario: URL vazia
- **WHEN** a URL não está definida
- **THEN** a aplicação inicia e as emissões ficam bloqueadas por falta de configuração
