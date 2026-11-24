# Spec Delta

## ADDED Requirements

### Requirement: Estado de entrega das mensagens
A tabela `messages` SHALL guardar o último estado de entrega (`sent`, `delivered`, `read` ou `failed`) e o instante da atualização, e MUST rejeitar valores fora desse conjunto.

#### Scenario: Estado inválido
- **WHEN** uma mensagem é gravada com estado de entrega `desconhecido`
- **THEN** o banco rejeita a gravação
