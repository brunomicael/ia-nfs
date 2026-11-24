# dps-generation Specification

## Purpose
Produzir a DPS da NFS-e Nacional (leiaute 1.01, não assinada) a partir exclusivamente de dados cadastrados e do rascunho aprovado pelo gestor, sem qualquer dado fiscal vindo da IA.

## Requirements

### Requirement: DPS montada a partir de dados cadastrados
O sistema SHALL montar a DPS com o prestador vindo do cliente (CNPJ, razão social, inscrição municipal, município e regime), o serviço vindo do perfil de nota (código de serviço nacional, código de tributação municipal, NBS, retenção e alíquota) e o valor, a descrição, o tomador e a competência vindos do rascunho.

#### Scenario: Pedido de pintura
- **WHEN** a DPS é gerada para um cliente do Simples com perfil "Serviço de pintura" e valor 1500.00
- **THEN** o XML contém o CNPJ do cliente, o código de serviço de 6 dígitos do perfil e `vServ` igual a `1500.00`

#### Scenario: Código com máscara
- **WHEN** o perfil guarda o código de serviço como `07.02.01`
- **THEN** a DPS usa `070201`

### Requirement: Ambiente de homologação
A DPS SHALL ser gerada sempre com ambiente de homologação (`tpAmb=2`), emitente prestador e versão de leiaute fixada, e o sistema MUST NOT gerar DPS de produção no MVP.

#### Scenario: Ambiente fixo
- **WHEN** qualquer DPS é gerada
- **THEN** `tpAmb` é `2`, `tpEmit` é `1` e `versao` é `1.01`

### Requirement: Identificador e numeração por cliente
Cada DPS SHALL ter um identificador de 45 caracteres composto por município emissor, tipo de inscrição, CNPJ, série e número, e o número MUST ser alocado por cliente com trava, sem repetição, e mantido nas edições do mesmo pedido.

#### Scenario: Dois pedidos do mesmo cliente
- **WHEN** duas solicitações do mesmo cliente geram DPS
- **THEN** recebem números diferentes e consecutivos na mesma série

#### Scenario: Edição do rascunho
- **WHEN** o rascunho de um pedido é editado e a DPS é regenerada
- **THEN** a série e o número da DPS continuam os mesmos

#### Scenario: Alocação simultânea
- **WHEN** duas alocações para o mesmo cliente ocorrem ao mesmo tempo
- **THEN** os números são distintos

### Requirement: Mapeamento do regime tributário
O sistema SHALL mapear o regime do cliente para a situação perante o Simples Nacional da DPS (não optante, MEI, ME/EPP) e SHALL NOT informar a alíquota de ISS da DPS para optantes do Simples Nacional.

#### Scenario: Cliente do Simples
- **WHEN** a DPS é gerada para um cliente `simples_nacional`
- **THEN** a situação perante o Simples é ME/EPP e a DPS não contém alíquota de ISS

#### Scenario: Cliente de lucro presumido
- **WHEN** a DPS é gerada para um cliente `lucro_presumido`
- **THEN** a situação é não optante e a DPS contém a alíquota do perfil

### Requirement: Tomador opcional
A DPS SHALL incluir o tomador somente quando houver documento válido (CPF ou CNPJ) e nome, e MUST omiti-lo quando o tomador não estiver identificado.

#### Scenario: Tomador com CPF
- **WHEN** o rascunho tem tomador com nome e CPF válido
- **THEN** a DPS contém o tomador com o CPF informado

#### Scenario: Sem tomador identificado
- **WHEN** o rascunho não tem documento de tomador
- **THEN** a DPS não contém o grupo do tomador

### Requirement: DPS sem assinatura e sem grupo IBS/CBS
A DPS gerada SHALL ser um XML não assinado e MUST NOT conter o grupo de IBS/CBS nem valores de CBS/IBS.

#### Scenario: Conteúdo gerado
- **WHEN** a DPS é gerada
- **THEN** não há elemento de assinatura nem de IBS/CBS

### Requirement: Nenhum dado fiscal vem da IA
O gerador SHALL ler código de serviço, NBS, retenção e alíquota somente do perfil cadastrado, e MUST NOT usar o conteúdo extraído pela IA para esses campos.

#### Scenario: Extração com campos fiscais
- **WHEN** o texto extraído contém um código de serviço ou alíquota
- **THEN** a DPS usa apenas os valores do perfil
