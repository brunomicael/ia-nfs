# Spec Delta

## MODIFIED Requirements

### Requirement: Perfis de nota
O gestor SHALL cadastrar um ou mais perfis por cliente com nome, ao menos uma palavra-chave, código de serviço nacional, descrição padrão e alíquota de ISS entre 0 e 5 (percentual), e MAY informar código de tributação municipal, NBS, retenção, tomador padrão, código de atividade do Simples Nacional (`cAtivSN`, 2 dígitos) e classificação tributária do IBS/CBS (`cClassTrib`, 6 dígitos).

#### Scenario: Perfil completo
- **WHEN** o gestor cadastra um perfil com todos os campos obrigatórios
- **THEN** o perfil é criado como ativo

#### Scenario: Campo obrigatório ausente
- **WHEN** o perfil não tem `cod_servico_nacional`
- **THEN** a resposta é 422

#### Scenario: Alíquota fora da faixa
- **WHEN** `aliquota_iss` é maior que 5
- **THEN** a resposta é 422

#### Scenario: Códigos da prévia CBS/IBS
- **WHEN** o gestor informa `cAtivSN` "01" e `cClassTrib` "000001"
- **THEN** o perfil guarda os dois códigos

#### Scenario: Código fora do formato
- **WHEN** `cClassTrib` tem 5 dígitos ou `cAtivSN` tem letras
- **THEN** a resposta é 422 com a mensagem do campo

## ADDED Requirements

### Requirement: Dados fictícios para a prévia CBS/IBS
O seed de desenvolvimento SHALL preencher dados fictícios para demonstrar a prévia em ao menos um cliente do Simples: `cAtivSN` e `cClassTrib` válidos no catálogo da versão fixada, opção de IBS/CBS e alíquotas efetivas da competência corrente. Esses dados MUST ser marcados como fictícios e MUST NOT ser usados como dados reais de clientes.

#### Scenario: Seed de desenvolvimento
- **WHEN** o seed roda em `APP_ENV=dev`
- **THEN** o primeiro cliente tem perfil com `cAtivSN`/`cClassTrib` e alíquotas efetivas fictícias da competência corrente
