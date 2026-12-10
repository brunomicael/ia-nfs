# ai-circuit-breaker Specification

## Purpose
Evitar chamadas repetidas a um provedor de IA em falha, desviando as solicitações para o gestor sem perdê-las.

## Requirements

### Requirement: Três estados
O breaker MUST ter os estados fechado, aberto e meio-aberto. Fechado abre ao atingir N falhas em uma janela; aberto bloqueia chamadas até o fim do cooldown; meio-aberto permite uma chamada de teste, que fecha o breaker se der certo e o reabre se falhar. Limiar, janela e cooldown MUST ser configuráveis (valores iniciais propostos: 5 falhas em 60 s, cooldown 30 s).

#### Scenario: Abertura
- **WHEN** ocorrem falhas de provedor em número igual ao limiar dentro da janela
- **THEN** o breaker passa a aberto

#### Scenario: Recuperação
- **WHEN** o cooldown termina e a chamada de teste tem sucesso
- **THEN** o breaker volta a fechado

#### Scenario: Teste falha
- **WHEN** a chamada de teste do meio-aberto falha
- **THEN** o breaker volta a aberto e reinicia o cooldown

### Requirement: Desvio para o gestor
Com o breaker aberto, a solicitação MUST ir a `needs_human` com aviso legível, sem chamar a IA, e a transição MUST ser auditada como as demais.

#### Scenario: Breaker aberto
- **WHEN** chega uma mensagem com o breaker aberto
- **THEN** a solicitação aparece na fila como `needs_human` e nenhuma chamada ao provedor é feita

### Requirement: Só falhas do provedor contam
Falhas de autenticação, saída inválida e recusa do modelo MUST NOT abrir o breaker; apenas limite de taxa, conexão e erros 5xx contam.

#### Scenario: Chave inválida
- **WHEN** a chave é recusada várias vezes
- **THEN** o breaker permanece fechado e o aviso de chave inválida continua o existente
