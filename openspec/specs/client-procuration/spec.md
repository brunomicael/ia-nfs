# client-procuration Specification

## Purpose
Registrar, por cliente, a procuração e-CAC outorgada ao escritório e sua situação, sem guardar segredos.

## Requirements

### Requirement: Cadastro de procuração por cliente
O gestor SHALL poder registrar, editar e consultar a procuração de um cliente com serviços outorgados, validade, situação, data e forma de verificação. O sistema MUST NOT armazenar certificado, senha nem token nesse registro.

#### Scenario: Registrar procuração
- **WHEN** o gestor registra uma procuração com serviços e validade futura
- **THEN** o registro é criado com situação informada, vinculado ao cliente do escritório, e a ação é auditada

#### Scenario: Operador sem acesso
- **WHEN** um operador tenta registrar ou editar a procuração
- **THEN** a resposta é 403 e nada é gravado

### Requirement: Situação derivada da validade
A situação exibida SHALL ser `expirada` quando a validade já passou, independentemente do valor gravado, e `pendente` MUST NOT contar como procuração utilizável.

#### Scenario: Validade vencida
- **WHEN** a validade é anterior à data atual
- **THEN** a procuração é exibida como `expirada` e não satisfaz nenhum critério de prontidão

### Requirement: Verificação rotulada
Toda procuração SHALL indicar se foi verificada de forma `manual` ou por `consulta_oficial`, e o painel MUST exibir o rótulo e a data. Procuração com verificação mais antiga que o limite configurado SHALL gerar alerta.

#### Scenario: Verificação antiga
- **WHEN** a última verificação passou do limite
- **THEN** o painel mostra alerta "verificação desatualizada"

### Requirement: Isolamento e auditoria
Procurações SHALL respeitar `tenant_id`; acesso a cliente de outro escritório MUST retornar 404. Criar, alterar e remover MUST gerar registro de auditoria sem dados sensíveis.

#### Scenario: Cliente de outro escritório
- **WHEN** o gestor consulta a procuração de um cliente de outro escritório
- **THEN** a resposta é 404
