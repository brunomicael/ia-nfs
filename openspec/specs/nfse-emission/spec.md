# nfse-emission Specification

## Purpose
Transmitir à API Nacional somente DPS aprovadas pelo gestor, sem duplicidade, e levar cada resultado ao estado e aos registros corretos.

## Requirements

### Requirement: Emissão somente após aprovação válida
A emissão SHALL ocorrer apenas para solicitação em `approved_emission` com aprovação `approve_emission` ainda não usada cujo snapshot coincida com o rascunho atual, e MUST NOT transmitir em qualquer outra situação.

#### Scenario: Solicitação sem aprovação
- **WHEN** o job de emissão roda para uma solicitação que não está em `approved_emission`
- **THEN** nada é assinado nem transmitido

#### Scenario: Aprovação invalidada
- **WHEN** o rascunho mudou depois da aprovação
- **THEN** nada é transmitido e a solicitação vai a `emission_error` com o motivo

#### Scenario: Aprovação já usada
- **WHEN** a aprovação já foi consumida por uma emissão anterior
- **THEN** nada é transmitido

### Requirement: Pré-requisitos ausentes bloqueiam a emissão
Sem certificado utilizável do cliente ou sem URL de Produção Restrita configurada, a solicitação SHALL ir a `blocked_credentialing` com o motivo e nada MUST ser transmitido.

#### Scenario: Cliente sem certificado
- **WHEN** a emissão é tentada para um cliente sem certificado
- **THEN** a solicitação fica `blocked_credentialing` com o motivo legível

### Requirement: Consulta antes de enviar
Antes de todo envio, o sistema SHALL consultar se já existe NFS-e para o identificador da DPS e, se existir, MUST recuperá-la sem reenviar a DPS.

#### Scenario: DPS já autorizada
- **WHEN** a consulta indica que a NFS-e já foi gerada
- **THEN** a NFS-e é recuperada e registrada e nenhum `POST` é feito

#### Scenario: Retomada após queda
- **WHEN** o job é reexecutado depois de um envio cujo resultado não foi registrado
- **THEN** a consulta evita um segundo envio

### Requirement: NFS-e autorizada
Ao ser autorizada, o sistema SHALL guardar a DPS assinada e o XML da NFS-e com hash, registrar a chave de acesso, marcar a aprovação como usada e levar a solicitação a `issued`.

#### Scenario: Autorização
- **WHEN** a API autoriza a nota
- **THEN** existem dois documentos com hash, a chave está registrada, a aprovação está usada e o estado é `issued`

### Requirement: Rejeição devolve à fila
Ao ser rejeitada, o sistema SHALL gravar códigos e mensagens, marcar a aprovação como usada, levar a solicitação a `emission_error` e exibir o erro legível ao gestor, que MUST poder corrigir o rascunho e aprovar de novo.

#### Scenario: Rejeição pela API
- **WHEN** a API rejeita a DPS com um código e uma descrição
- **THEN** a solicitação fica `emission_error` e o detalhe mostra o código e a descrição

#### Scenario: Correção e nova aprovação
- **WHEN** o gestor edita o rascunho e aprova de novo
- **THEN** uma nova emissão é feita com a nova versão

### Requirement: Falhas de comunicação não alteram o estado
Falhas transitórias SHALL ser retentadas com recuo e, esgotadas, registradas na emissão sem mudar o estado da solicitação, e o gestor MUST poder tentar emitir novamente.

#### Scenario: API fora do ar
- **WHEN** todas as tentativas falham por indisponibilidade
- **THEN** a solicitação continua `approved_emission` e a emissão registra a falha

#### Scenario: Reenvio manual
- **WHEN** o gestor aciona "Tentar emitir novamente"
- **THEN** uma nova emissão é enfileirada, precedida da consulta de duplicidade

### Requirement: Credenciamento negado
Respostas 401 ou 403 da API SHALL levar a solicitação a `blocked_credentialing` com a orientação de verificar o credenciamento do contribuinte.

#### Scenario: Certificado não credenciado
- **WHEN** a API responde 403
- **THEN** a solicitação fica `blocked_credentialing`

### Requirement: Auditoria sem dados sensíveis
Cada etapa da emissão (início, bloqueio, consulta, envio, resultado) MUST gerar auditoria com autor `system`, sem o certificado, a senha, o XML completo nem documentos de tomador.

#### Scenario: Emissão concluída
- **WHEN** uma emissão termina
- **THEN** a auditoria lista as etapas e não contém o XML nem o certificado

### Requirement: Situação da emissão no detalhe
O detalhe SHALL mostrar tentativas, resultado, erros legíveis, chave de acesso e o download do XML da NFS-e quando existir.

#### Scenario: Nota emitida
- **WHEN** o gestor abre uma solicitação `issued`
- **THEN** vê a chave de acesso e o link para o XML da NFS-e
