# ai-extraction Specification

## Purpose
Interpretar o pedido do cliente com IA de forma controlada: o modelo só extrai e classifica, o código valida, e qualquer dúvida vai ao gestor.

## Requirements

### Requirement: Saída estruturada validada
O sistema SHALL obter da IA um JSON com intenção, valor, perfil sugerido, tomador, competência, campos faltantes, confiança e resumo para o gestor, e MUST validá-lo novamente no backend contra o esquema definido, rejeitando valores fora dele.

#### Scenario: Pedido de nota completo
- **WHEN** o cliente escreve "Bom dia, preciso de uma nota fiscal de R$ 1.500,00 referente ao serviço de pintura"
- **THEN** a extração tem intenção `emitir_nota_fiscal`, valor 1500.00 e o perfil "Serviço de pintura" do cliente

#### Scenario: Saída inválida
- **WHEN** a IA devolve um JSON fora do esquema
- **THEN** o sistema tenta uma única vez de novo e, se falhar outra vez, a solicitação vai a `needs_human`

### Requirement: Intenções fora do escopo
Qualquer intenção diferente de `emitir_nota_fiscal` SHALL gerar solicitação `needs_human` com a intenção registrada, e nada MUST ser executado.

#### Scenario: Declaração de faturamento
- **WHEN** o cliente pede "preciso da declaração de faturamento"
- **THEN** a solicitação fica `needs_human` com intenção `declaracao_faturamento` e nenhum rascunho é criado

### Requirement: Perfil de nota somente entre os cadastrados
O sistema MUST usar apenas perfis ativos do próprio cliente, escolhidos por ID informado à IA e confirmados no código por palavras-chave, e SHALL encaminhar a `needs_human` quando nenhum perfil puder ser identificado com segurança; a IA MUST NOT definir código de serviço, NBS, alíquota ou retenção.

#### Scenario: Serviço sem perfil
- **WHEN** o cliente pede uma nota de um serviço que não tem perfil cadastrado
- **THEN** a solicitação vai a `needs_human` com o motivo "serviço sem perfil cadastrado"

#### Scenario: ID inventado
- **WHEN** a IA devolve um ID de perfil que não pertence ao cliente
- **THEN** o ID é descartado e o perfil só é aceito se as palavras-chave o identificarem

### Requirement: Valor reconferido por parser
O valor extraído pela IA SHALL ser comparado com os valores em reais encontrados no texto por um parser determinístico, e qualquer divergência MUST encaminhar a solicitação a `needs_human` com alerta.

#### Scenario: Divergência
- **WHEN** a IA informa 1500.00 mas o texto contém apenas "R$ 150,00"
- **THEN** a solicitação vai a `needs_human` com o alerta de divergência de valor

#### Scenario: Valor ausente
- **WHEN** nem a IA nem o parser encontram valor
- **THEN** a solicitação fica `awaiting_info` com `missing_fields` contendo `amount`

### Requirement: Confiança e escalonamento de modelo
Quando a primeira tentativa falhar na validação ou tiver confiança abaixo do limiar do escritório (padrão 0,80), o sistema SHALL reprocessar uma única vez com o modelo secundário, se habilitado, e MUST encaminhar a `needs_human` se a confiança continuar abaixo do limiar.

#### Scenario: Baixa confiança no primário
- **WHEN** o modelo primário responde com confiança 0,60 e o secundário com 0,92
- **THEN** a extração do secundário é usada e ambas as chamadas ficam registradas

#### Scenario: Fallback desligado
- **WHEN** a confiança é 0,60 e o escalonamento está desligado
- **THEN** a solicitação vai a `needs_human`

### Requirement: Privacidade dos dados enviados ao modelo
O sistema SHALL enviar ao modelo apenas o texto das mensagens, o nome do cliente e a lista de perfis (ID, nome, palavras-chave), MUST mascarar CPF e CNPJ no texto antes do envio, e SHALL obter o documento do tomador por parser de código com validação dos dígitos verificadores.

#### Scenario: CPF no texto
- **WHEN** a mensagem contém "tomador João, CPF 529.982.247-25"
- **THEN** o texto enviado ao modelo não contém o CPF e o rascunho recebe o documento extraído por código

### Requirement: Rascunho sem DPS e destino final
Para pedido completo (valor e perfil válidos), o sistema SHALL criar um rascunho de NFS-e com valor, perfil, descrição, tomador e competência, gerar e validar a DPS desse rascunho, e marcar a solicitação como `awaiting_review`; nenhuma transmissão MUST ocorrer, e uma DPS com erros SHALL manter a solicitação em revisão com os erros registrados.

#### Scenario: Pedido completo
- **WHEN** a análise conclui com valor e perfil válidos
- **THEN** existe um `nfse_drafts` com `valor` exato em `Decimal`, DPS gerada e sem erros, e a solicitação está em `awaiting_review`

#### Scenario: Dados que impedem a DPS
- **WHEN** a análise conclui mas a DPS resultante tem erros
- **THEN** o rascunho guarda os erros, a solicitação fica em `awaiting_review` e a aprovação permanece bloqueada

### Requirement: Somente ferramentas permitidas
A IA SHALL ter acesso apenas às ferramentas `get_client_profile`, `get_invoice_profiles`, `prepare_nfse_draft`, `get_request_status` e `flag_for_manager`, e MUST NOT existir ferramenta de emissão, envio, acesso a certificado ou cálculo de tributo.

#### Scenario: Registro de ferramentas
- **WHEN** o conjunto de ferramentas é listado
- **THEN** contém exatamente essas cinco, nenhuma capaz de enviar ao cliente ou emitir nota

### Requirement: Auditoria das chamadas de IA
Cada chamada ao modelo MUST gerar registro em `llm_calls` (modelo, tokens de entrada e saída, latência, status) e em `audit_logs` com ator `llm`, sem chave de API nem texto bruto do cliente nos detalhes.

#### Scenario: Chamada concluída
- **WHEN** uma análise chama o modelo
- **THEN** existem `llm_calls` e `audit_logs` correspondentes, sem a chave

### Requirement: Intenção escolhida pelo cliente
Quando a intenção vier da escolha do cliente no menu, o sistema SHALL usá-la como intenção da solicitação e a IA MUST NOT reclassificá-la nem escolher o perfil de nota. A IA SHALL, no máximo, normalizar campos de texto livre, sem decidir código de serviço, NBS, alíquota, retenção nem cálculo de tributo.

#### Scenario: Intenção fixada pela escolha
- **WHEN** o cliente escolheu "Emitir nota fiscal" e respondeu as perguntas
- **THEN** a solicitação tem intenção `emitir_nota_fiscal` e perfil escolhido por ele, sem classificação pela IA

#### Scenario: Texto livre sem menu
- **WHEN** o cliente escreve um pedido completo sem passar pelo menu
- **THEN** a IA classifica e extrai como hoje
