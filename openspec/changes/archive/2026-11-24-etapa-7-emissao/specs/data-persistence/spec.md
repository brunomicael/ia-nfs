# Spec Delta

## ADDED Requirements

### Requirement: Registro das emissões
O banco SHALL guardar, por tentativa de emissão, a solicitação, a versão do rascunho, o identificador da DPS, a situação (`sending`, `authorized`, `rejected`, `unavailable`, `blocked`), o número de tentativas, a chave de acesso, o status HTTP e os erros retornados, e MUST rejeitar situação fora desse conjunto.

#### Scenario: Situação inválida
- **WHEN** uma emissão é gravada com situação `quase`
- **THEN** o banco rejeita a gravação

#### Scenario: Rejeição registrada
- **WHEN** a API rejeita uma DPS
- **THEN** a emissão guarda os códigos e as descrições recebidos
