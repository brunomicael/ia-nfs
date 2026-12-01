# Spec Delta

## ADDED Requirements

### Requirement: Intenção escolhida pelo cliente
Quando a intenção vier da escolha do cliente no menu, o sistema SHALL usá-la como intenção da solicitação e a IA MUST NOT reclassificá-la nem escolher o perfil de nota. A IA SHALL, no máximo, normalizar campos de texto livre, sem decidir código de serviço, NBS, alíquota, retenção nem cálculo de tributo.

#### Scenario: Intenção fixada pela escolha
- **WHEN** o cliente escolheu "Emitir nota fiscal" e respondeu as perguntas
- **THEN** a solicitação tem intenção `emitir_nota_fiscal` e perfil escolhido por ele, sem classificação pela IA

#### Scenario: Texto livre sem menu
- **WHEN** o cliente escreve um pedido completo sem passar pelo menu
- **THEN** a IA classifica e extrai como hoje
