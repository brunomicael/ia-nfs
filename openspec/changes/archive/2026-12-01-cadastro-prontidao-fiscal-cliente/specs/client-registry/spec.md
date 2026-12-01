# Spec Delta

## ADDED Requirements

### Requirement: Procuração e prontidão no cadastro do cliente
O detalhe do cliente no painel SHALL exibir a procuração e a seção de prontidão por fase, e o gestor MUST poder editar a procuração a partir dele.

#### Scenario: Detalhe do cliente
- **WHEN** o gestor abre o cliente no painel
- **THEN** vê a situação da procuração e o checklist por fase com os itens faltando

#### Scenario: Desativar cliente
- **WHEN** o cliente é desativado
- **THEN** a procuração e o histórico permanecem consultáveis e o cliente deixa de aparecer na matriz de prontidão
