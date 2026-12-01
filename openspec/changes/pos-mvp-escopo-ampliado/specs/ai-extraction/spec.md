# Spec Delta

## MODIFIED Requirements

### Requirement: Intenções fora do escopo
Intenção diferente de `emitir_nota_fiscal` SHALL gerar solicitação `needs_human` com a intenção registrada e nada MUST ser executado, exceto `declaracao_faturamento`, `recalcular_guia` e `atualizar_parcelamento` quando a flag da fase correspondente estiver ligada e o cliente tiver procuração: nesses casos a solicitação SHALL abrir a preparação própria, e a IA MUST NOT informar valores fiscais.

#### Scenario: Declaração de faturamento
- **WHEN** o cliente pede "preciso da declaração de faturamento" e `FEATURE_PGDAS` está desligada
- **THEN** a solicitação fica `needs_human` com intenção `declaracao_faturamento` e nenhum rascunho é criado

#### Scenario: Declaração com a flag ligada
- **WHEN** o mesmo pedido chega com a flag ligada e procuração cadastrada
- **THEN** a solicitação abre a preparação da declaração, sem valores vindos da IA
