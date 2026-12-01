# client-readiness Specification

## Purpose
Mostrar ao gestor, por cliente e por fase, quais dados e credenciais já estão cadastrados e quais faltam, sem bloquear nenhum fluxo.

## Requirements

### Requirement: Checklist por cliente e fase
O sistema SHALL calcular, a partir dos dados cadastrados, uma lista de critérios por fase (prévia RTC Simples, RTC Regime Regular, IBS/CBS na DPS, emissão em produção, declaração PGDAS-D, guias e parcelamentos), cada um `ok` ou `faltando` com o motivo em português. O resultado MUST ser calculado na consulta, sem armazenamento.

#### Scenario: Cliente completo para a prévia
- **WHEN** o cliente do Simples tem anexo, opção IBS/CBS, perfil com NBS, `cAtivSN`, `cClassTrib` e alíquotas da competência
- **THEN** todos os critérios da fase de prévia RTC Simples estão `ok`

#### Scenario: Alíquotas ausentes
- **WHEN** não há alíquotas efetivas para a competência corrente
- **THEN** o critério correspondente está `faltando` com a explicação

#### Scenario: Procuração ausente
- **WHEN** o cliente não tem procuração utilizável
- **THEN** os critérios das fases de declaração e guias aparecem `faltando`

### Requirement: Fonte oficial confirmada
O critério de fases dependentes de leiaute ou de serviço oficial SHALL exigir um registro recente de fonte oficial verificada para o assunto, com URL, versão e data de verificação.

#### Scenario: Sem fonte registrada
- **WHEN** não existe registro de fonte para o leiaute IBS/CBS
- **THEN** o critério da fase IBS/CBS na DPS está `faltando` com "fonte oficial não confirmada"

### Requirement: Informativo e sem efeito nos fluxos
O checklist MUST NOT alterar estado de solicitação, aprovação, emissão, envio ou DPS, e MUST NOT ser consultado por fluxos fiscais para decidir ou bloquear. A tela SHALL exibir o aviso "prontidão de cadastro; não garante aceitação pelo órgão".

#### Scenario: Fluxo existente
- **WHEN** um cliente com checklist incompleto tem uma solicitação aprovada
- **THEN** a emissão segue as regras já vigentes, sem consulta ao checklist

### Requirement: Visão consolidada
O gestor SHALL ver uma matriz de todos os clientes ativos por fase, com contagem de critérios faltando, e MUST NOT ver clientes de outros escritórios. Operadores MUST NOT acessar a visão.

#### Scenario: Matriz
- **WHEN** o gestor abre a página de prontidão
- **THEN** cada cliente ativo aparece com o estado de cada fase e link para o detalhe
