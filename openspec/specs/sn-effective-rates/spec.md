# sn-effective-rates Specification

## Purpose
Permitir que o gestor registre as alíquotas efetivas de CBS e IBS do Simples Nacional de cada cliente por competência, para que a prévia informativa possa ser calculada sem que o sistema ou a IA inventem esses valores.

## Requirements

### Requirement: Cadastro por cliente e competência
O gestor SHALL cadastrar, para um cliente do Simples e uma competência (mês), as alíquotas efetivas por anexo (I a V), os indicadores de fator "r" e de impedimento por sublimite. Os dados de cada anexo são:
- CBS e IBS;
- nos anexos III a V, também o par sem redistribuição do ISS.

Cada cliente MUST ter no máximo um cadastro por competência, e um novo envio para a mesma competência SHALL substituir o anterior.

#### Scenario: Cadastro do mês
- **WHEN** o gestor informa as alíquotas do Anexo III de novembro/2026 de um cliente
- **THEN** o cadastro é gravado para o cliente e a competência 2026-11

#### Scenario: Mesma competência de novo
- **WHEN** o gestor envia de novo as alíquotas de 2026-11
- **THEN** o cadastro anterior é substituído e continua existindo um só para essa competência

### Requirement: Validação das alíquotas
As alíquotas SHALL ser percentuais decimais entre 0 e 100, com no máximo 4 casas decimais. Pelo menos um anexo MUST ter CBS informada. A alíquota de IBS MAY ficar vazia só quando houver impedimento por sublimite. Valores inválidos MUST ser recusados com mensagem por campo.

#### Scenario: Alíquota inválida
- **WHEN** o gestor informa CBS de 150
- **THEN** o cadastro é recusado com 422 e a mensagem do campo

#### Scenario: Nenhum anexo
- **WHEN** nenhuma alíquota é informada
- **THEN** o cadastro é recusado

### Requirement: Acesso e auditoria
Só o gestor SHALL ver e alterar as alíquotas (painel e API JSON). Toda criação, substituição e remoção MUST ser auditada. Os cadastros de outro escritório MUST responder 404.

#### Scenario: Operador
- **WHEN** um operador tenta cadastrar alíquotas
- **THEN** a resposta é 403

#### Scenario: Substituição auditada
- **WHEN** o gestor substitui as alíquotas de uma competência
- **THEN** existe uma auditoria com o cliente, a competência e o autor

### Requirement: Origem humana dos valores
As alíquotas efetivas SHALL vir exclusivamente do cadastro do gestor. A IA MUST NOT ler nem escrever esses valores, e o sistema MUST NOT estimá-los quando faltarem.

#### Scenario: Competência sem cadastro
- **WHEN** não há alíquotas para a competência de uma solicitação
- **THEN** nenhuma alíquota é estimada e a prévia fica indisponível com o motivo
