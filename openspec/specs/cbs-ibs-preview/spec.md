# cbs-ibs-preview Specification

## Purpose
Mostrar ao gestor, antes da aprovação, uma prévia informativa de CBS e IBS da NFS-e calculada pela Calculadora RTC – Simples Nacional oficial, sem nunca alterar a DPS nem bloquear a solicitação.

## Requirements

### Requirement: Disparo após DPS válida e a cada edição
O sistema SHALL calcular a prévia de forma assíncrona sempre que uma versão do rascunho passar a ter DPS válida, tanto na análise quanto na edição. O resultado SHALL ser vinculado a essa versão do rascunho. Um rascunho com DPS inválida MUST NOT gerar prévia.

#### Scenario: DPS válida na análise
- **WHEN** a análise deixa a solicitação `awaiting_review` com DPS válida
- **THEN** uma prévia é enfileirada para a versão 1 do rascunho

#### Scenario: Edição do valor
- **WHEN** o gestor edita o valor e a nova versão tem DPS válida
- **THEN** uma nova prévia é registrada para a nova versão, e a prévia anterior continua vinculada à versão anterior

#### Scenario: DPS inválida
- **WHEN** a edição gera DPS com erros
- **THEN** nenhuma prévia é calculada para essa versão

### Requirement: Entrada a partir de dados cadastrados
A entrada da calculadora SHALL ser montada só a partir da DPS válida da versão, do perfil, do cliente e das alíquotas efetivas cadastradas para a competência. A operação é NFS-e (`tpDoc` 91), com um único item e a data igual à competência. Nenhum dado MUST vir da IA, e a entrada MUST NOT conter CPF/CNPJ do tomador.

#### Scenario: Entrada montada
- **WHEN** a prévia é calculada para um cliente do Simples com perfil e alíquotas completos
- **THEN** a entrada traz `tpDoc` 91, a competência, o valor do serviço, NBS, `cAtivSN` e `cClassTrib` do perfil, a opção de apuração do cliente e as alíquotas da competência, sem documento do tomador

### Requirement: Prévia indisponível sem chamar a calculadora
Sem dado obrigatório, o sistema SHALL registrar a prévia como `indisponivel` com o motivo, MUST NOT chamar a calculadora e MUST seguir o fluxo normalmente. Isso vale para cliente fora do Simples, perfil sem `cAtivSN` ou `cClassTrib`, competência sem alíquotas efetivas e `RTC_SIMPLES_URL` vazia.

#### Scenario: Competência sem alíquotas
- **WHEN** não há alíquotas efetivas cadastradas para a competência do rascunho
- **THEN** a prévia fica `indisponivel` com o motivo "alíquotas efetivas não cadastradas para a competência" e a calculadora não é chamada

#### Scenario: Cliente fora do Simples
- **WHEN** o cliente é do lucro presumido
- **THEN** a prévia fica `indisponivel` e o detalhe mostra "não aplicável"

### Requirement: Falha da calculadora não bloqueia
Um timeout, falha de conexão ou HTTP 5xx SHALL ser repetido uma vez e, se persistir, registrado como `indisponivel`. Uma resposta 4xx SHALL ser registrada como `erro` com a mensagem. Em nenhum caso o estado da solicitação MUST mudar.

#### Scenario: Calculadora fora do ar
- **WHEN** a calculadora não responde nas duas tentativas
- **THEN** a prévia fica `indisponivel`, a solicitação continua `awaiting_review` e o detalhe mostra "prévia indisponível"

### Requirement: Persistência completa do cálculo
Cada cálculo SHALL ser gravado em `tax_calculations` com a versão do rascunho, a data de referência, o request e a response completos, as versões da aplicação e da base informadas pela calculadora, o status e os alertas.

#### Scenario: Cálculo concluído
- **WHEN** a calculadora responde 200
- **THEN** existe um registro `ok` com o request, a response, a versão da app, a versão da base e a data de referência

### Requirement: A prévia nunca altera a DPS
O resultado da prévia MUST NOT alterar a DPS, o rascunho, a aprovação, os valores nem o estado da solicitação. Isso inclui não preencher nenhum grupo de IBS/CBS na DPS.

#### Scenario: DPS idêntica após a prévia
- **WHEN** uma prévia é calculada para uma versão do rascunho
- **THEN** o XML da DPS e o seu hash são idênticos aos de antes do cálculo, e o snapshot de aprovação continua válido

### Requirement: Itens não calculados são exibidos como tal
A situação de cada item devolvida pela calculadora SHALL ser registrada e exibida com o motivo e os erros: `CALCULADO`, `NAO_CALCULADO`, `NAO_IMPLEMENTADO`, `INCONSISTENCIA_ENTRADA` ou `FALHA_TECNICA`. Uma resposta 200 com o item não calculado MUST NOT ser apresentada como valor zero.

#### Scenario: Atividade inadmissível
- **WHEN** a calculadora devolve o item como `NAO_CALCULADO` com motivo `CATIVSN_INADMISSIVEL_NO_DOCUMENTO`
- **THEN** o detalhe mostra "não calculado" com a descrição do motivo, sem valores de CBS/IBS

### Requirement: Exibição informativa ao gestor
O detalhe SHALL mostrar o bloco "Prévia CBS/IBS — informativa" da versão vigente do rascunho, com:
- situação, base, alíquotas e valores de CBS e IBS;
- memória de cálculo, erros e alertas;
- versões da calculadora e da base e data de referência;
- o aviso fixo "Prévia calculada pela Calculadora de Tributos da Receita Federal. Não altera a nota emitida.";
- o motivo, quando a prévia estiver indisponível.

#### Scenario: Prévia calculada
- **WHEN** o gestor abre uma solicitação com prévia `ok`
- **THEN** vê os valores de CBS e IBS, a memória de cálculo, as versões e o aviso fixo

#### Scenario: Prévia de versão antiga
- **WHEN** a última prévia pertence a uma versão anterior do rascunho
- **THEN** o bloco indica que a prévia está desatualizada

### Requirement: Alerta de opção de IBS/CBS não informada
Quando o cliente tem `opcao_ibs_cbs = nao_informado`, a prévia SHALL ser calculada supondo a apuração de IBS e CBS pelo Simples (no DAS). O bloco MUST mostrar o alerta de que o gestor precisa confirmar a opção do cliente.

#### Scenario: Opção não informada
- **WHEN** o cliente do Simples tem a opção de IBS/CBS não informada
- **THEN** o bloco mostra o alerta pedindo a confirmação da opção, junto com a prévia

### Requirement: Recálculo manual
O gestor e o operador SHALL poder recalcular a prévia da versão vigente (`POST /requests/{id}/rtc-preview` e o formulário do painel com CSRF) em solicitações com DPS válida. Cada pedido MUST ser auditado, e o pedido MUST ser recusado com 409 quando não houver DPS válida.

#### Scenario: Recalcular após cadastrar alíquotas
- **WHEN** o gestor cadastra as alíquotas da competência e pede o recálculo
- **THEN** uma nova prévia é enfileirada para a versão vigente

#### Scenario: Sem DPS válida
- **WHEN** o recálculo é pedido para uma solicitação sem DPS válida
- **THEN** a resposta é 409 e nada é enfileirado

### Requirement: Auditoria da prévia
Cada cálculo SHALL gerar auditoria com autor `system`, informando versão do rascunho, status e motivo. A auditoria MUST NOT conter o request nem a response completos, e cada evento SHALL aparecer na linha do tempo.

#### Scenario: Prévia registrada
- **WHEN** uma prévia é concluída ou fica indisponível
- **THEN** a linha do tempo mostra o evento com o status, e a auditoria não traz os payloads

### Requirement: Calculadora oficial fixada em versão
O sistema SHALL usar a Calculadora RTC – Simples Nacional oficial e os scripts da base oficiais, sem modificação. Ambos ficam fixados em tags com os commits registrados no README, com licença e créditos preservados. A calculadora SHALL rodar como serviço `rtc-simples` no compose, no perfil offline, com healthcheck.

#### Scenario: Subida do ambiente
- **WHEN** o ambiente é iniciado com o compose
- **THEN** o serviço `rtc-simples` fica saudável e informa as versões da aplicação e da base em `/api/versao`

### Requirement: Regressão da versão fixada
O repositório SHALL manter ao menos 5 casos de regressão (entrada e saída esperada), gravados a partir da versão fixada. Eles SHALL ser executáveis contra o container com uma flag explícita, para detectar mudanças ao atualizar a calculadora.

#### Scenario: Atualização da calculadora
- **WHEN** a tag é atualizada e os casos de regressão são executados
- **THEN** qualquer diferença de saída é apontada caso a caso
