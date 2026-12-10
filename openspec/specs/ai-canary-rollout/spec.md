# ai-canary-rollout Specification

## Purpose
Testar uma nova versão de prompt ou modelo em fração pequena e reproduzível do tráfego, voltando sozinho à versão estável quando ela se degrada.

## Requirements

### Requirement: Roteamento reproduzível
O sistema MUST escolher entre versão estável e candidata pelo hash do `request_id` e pelo peso configurado (padrão: 95% estável, 5% candidata); a mesma solicitação MUST cair sempre do mesmo lado, e com peso 0% toda solicitação usa a estável.

#### Scenario: Determinismo
- **WHEN** a mesma solicitação é roteada duas vezes
- **THEN** recebe a mesma versão

#### Scenario: Convergência
- **WHEN** um grande número de `request_id` é roteado com peso de 5%
- **THEN** a proporção da candidata converge para perto de 5%

### Requirement: Comparação por versão
Cada chamada MUST registrar a versão usada (`prompt_version`/`model_id`), permitindo comparar taxa de erro e custo lado a lado.

#### Scenario: Duas versões ativas
- **WHEN** há tráfego em ambas
- **THEN** o relatório mostra taxa de erro e custo de cada uma

### Requirement: Rollback automático
Se a taxa de erro da candidata exceder o limite configurado, com amostra mínima, o peso MUST voltar a 0% e o evento MUST ser gravado em `audit_logs` com versão, taxa observada e limite; o peso só volta a subir por ação explícita.

#### Scenario: Candidata degradada
- **WHEN** a candidata ultrapassa o limite de erro
- **THEN** o peso vai a 0% e há registro `canary_rollback` na auditoria

### Requirement: Regras fiscais inalteradas
O canary MUST trocar apenas prompt e modelo da extração; validações determinísticas (valor, perfil, confiança) e a aprovação do gestor MUST ser idênticas nas duas versões.

#### Scenario: Candidata sugere perfil inexistente
- **WHEN** a versão candidata devolve perfil que não é do cliente
- **THEN** a solicitação vai a `needs_human`, como na estável
