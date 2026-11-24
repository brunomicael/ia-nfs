# draft-editing Specification

## Purpose
Permitir que gestor e operador corrijam o rascunho da nota antes da aprovação, com rastreabilidade de cada versão e a DPS sempre revalidada.

## Requirements

### Requirement: Campos editáveis do rascunho
O gestor e o operador SHALL poder editar valor, descrição, nome e documento do tomador, competência e o perfil de nota (somente entre os perfis ativos do próprio cliente), e o sistema MUST NOT permitir editar código de serviço, alíquota, retenção ou dados do prestador por essa via.

#### Scenario: Corrigir o valor
- **WHEN** o operador altera o valor de 1500.00 para 1600.00
- **THEN** o rascunho passa a ter o novo valor e a DPS é regenerada com ele

#### Scenario: Perfil de outro cliente
- **WHEN** a edição informa um perfil que não pertence ao cliente
- **THEN** a resposta é 422 e nada muda

### Requirement: Cada edição cria uma nova versão
Cada edição aplicada SHALL criar uma nova versão do rascunho (versão anterior preservada), regenerar e revalidar a DPS, e a versão mais recente MUST ser a considerada pela aprovação.

#### Scenario: Duas edições
- **WHEN** o rascunho é editado duas vezes
- **THEN** existem três versões e a aprovação usa a terceira

### Requirement: Edição somente em estados editáveis
A edição SHALL ser permitida apenas em `awaiting_info`, `awaiting_review` e `emission_error`, e MUST ser recusada com 409 nos demais estados.

#### Scenario: Pedido já aprovado
- **WHEN** se tenta editar o rascunho de uma solicitação `approved_emission`
- **THEN** a resposta é 409 e nada muda

### Requirement: Retorno à revisão
Quando a edição deixar a DPS válida, uma solicitação `awaiting_info` ou `emission_error` SHALL passar a `awaiting_review` pela máquina de estados; com DPS inválida, o estado MUST permanecer e os erros ser exibidos.

#### Scenario: Informar o valor que faltava
- **WHEN** o gestor informa valor e perfil em uma solicitação `awaiting_info` e a DPS resultante é válida
- **THEN** a solicitação passa a `awaiting_review` com a aprovação habilitada

#### Scenario: Edição com erro
- **WHEN** a edição gera DPS inválida
- **THEN** o estado permanece e a tela lista os erros

### Requirement: Validação dos dados editados
Valor, competência e documento do tomador MUST ser validados na edição, com mensagens em português, e uma edição inválida SHALL NOT criar versão.

#### Scenario: Valor inválido
- **WHEN** o valor informado é negativo
- **THEN** a resposta é 422 e nenhuma versão é criada

### Requirement: Edição auditada sem dados pessoais
Cada edição MUST gerar registro de auditoria com autor, solicitação, nova versão e nomes dos campos alterados, sem gravar documentos do tomador nos detalhes.

#### Scenario: Auditoria
- **WHEN** o gestor edita o valor
- **THEN** existe registro com a nova versão e o campo `valor`, e sem o documento do tomador

### Requirement: Acesso por papel
A edição SHALL estar disponível a `gestor` e `operador`, com autenticação e CSRF, e MUST respeitar o isolamento entre escritórios.

#### Scenario: Sem sessão
- **WHEN** `PATCH /requests/{id}/draft` é chamado sem sessão
- **THEN** a resposta é 401
