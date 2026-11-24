# dps-validation Specification

## Purpose
Garantir que só uma DPS estruturalmente válida pelos esquemas oficiais e completa em dados fique apta à aprovação, com erros que o gestor consegue entender e corrigir.

## Requirements

### Requirement: Validação contra os XSDs oficiais fixados
O sistema SHALL validar toda DPS contra os XSDs oficiais da NFS-e Nacional na versão fixada em `resources/nfse/xsd/`, cuja origem, data e hash estejam registrados, e MUST NOT consultar a rede para isso.

#### Scenario: DPS válida
- **WHEN** uma DPS bem formada é validada
- **THEN** não há erros e o rascunho fica apto à aprovação

#### Scenario: Valor em formato inválido
- **WHEN** a DPS contém um valor fora do padrão do leiaute
- **THEN** a validação retorna erro apontando o campo do valor

### Requirement: Ajuste mínimo e controlado de um padrão do XSD
Como o padrão de série do XSD oficial usa âncoras que um validador XSD trata como texto literal e rejeita todo valor, o sistema SHALL aplicar em memória a substituição exata e única desse padrão, e MUST falhar de forma explícita se o texto original do XSD mudar.

#### Scenario: Série válida
- **WHEN** a DPS tem série `00001`
- **THEN** a validação a aceita

#### Scenario: XSD diferente do esperado
- **WHEN** o arquivo de esquema não contém o padrão original esperado
- **THEN** o carregamento falha com erro que explica a divergência

### Requirement: Regras de completude dos dados
Antes do XSD, o sistema SHALL verificar os dados exigidos para a DPS (prestador com CNPJ, município e regime; perfil com código de serviço de 6 dígitos; valor positivo com até 2 casas; descrição de até 2000 caracteres; documento do tomador válido; nome do tomador quando houver documento) e MUST registrar cada pendência como erro.

#### Scenario: Descrição longa
- **WHEN** a descrição tem mais de 2000 caracteres
- **THEN** há erro indicando o limite

#### Scenario: Tomador com documento e sem nome
- **WHEN** o tomador tem CPF e não tem nome
- **THEN** há erro pedindo o nome do tomador

### Requirement: Erros legíveis em português
Os erros SHALL ser mensagens em português que citam o campo em linguagem do gestor (por exemplo "Valor do serviço") e o problema, sem expor caminhos de XML nem termos técnicos do esquema.

#### Scenario: Erro de campo
- **WHEN** o XSD rejeita o valor do serviço
- **THEN** a mensagem exibida cita "Valor do serviço" e não contém `vServ` nem facetas do XSD

### Requirement: Resultado gravado no rascunho
O resultado da validação SHALL ser gravado no rascunho (`dps_xml` e `validation_errors`), e a aprovação MUST ficar bloqueada enquanto houver erro ou a DPS não existir.

#### Scenario: DPS com erro
- **WHEN** a validação encontra erros
- **THEN** o rascunho guarda os erros e a aprovação continua desabilitada com os motivos

### Requirement: Regras da Sefin fora desta validação
Rejeições que só a API Nacional aplica SHALL NOT ser reimplementadas nesta etapa e MUST ser tratadas ao transmitir (etapa 7), sem bloquear a aprovação por causa delas aqui.

#### Scenario: DPS estruturalmente válida
- **WHEN** a DPS passa no XSD e nas regras de completude
- **THEN** o sistema a considera válida para aprovação
