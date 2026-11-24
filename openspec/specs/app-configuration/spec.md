# app-configuration Specification

## Purpose
Garantir que a aplicação seja configurada exclusivamente por ambiente e que o MVP jamais opere contra a NFS-e de produção.

## Requirements

### Requirement: Configuração por variáveis de ambiente
O sistema SHALL ler sua configuração de variáveis de ambiente (opcionalmente de um arquivo `.env`), com o conjunto de chaves definido em `.env.example`, e MUST falhar na inicialização quando uma variável obrigatória estiver ausente ou inválida.

#### Scenario: Variável obrigatória ausente
- **WHEN** `DATABASE_URL` não está definida e a aplicação inicia
- **THEN** a inicialização falha com mensagem que nomeia a variável ausente

#### Scenario: Configuração válida
- **WHEN** todas as variáveis obrigatórias estão definidas
- **THEN** a aplicação inicia e expõe a configuração tipada aos módulos

### Requirement: Rejeição do ambiente de produção da NFS-e
O sistema MUST rejeitar na inicialização qualquer valor de `NFSE_AMBIENTE` diferente de `producao_restrita`, e o código SHALL NOT conter URL de produção da NFS-e.

#### Scenario: Ambiente de produção informado
- **WHEN** `NFSE_AMBIENTE=producao` e a aplicação inicia
- **THEN** a inicialização é abortada com erro explícito e nenhum serviço é iniciado

#### Scenario: Ambiente restrito informado
- **WHEN** `NFSE_AMBIENTE=producao_restrita`
- **THEN** a aplicação inicia normalmente

### Requirement: Segredos fora de logs e do código
O sistema SHALL NOT registrar em log valores de variáveis marcadas como segredo (tokens, App Secret, chaves), e `.env` MUST estar fora do controle de versão.

#### Scenario: Registro da configuração na inicialização
- **WHEN** a aplicação registra um resumo da configuração carregada
- **THEN** os valores de `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_APP_SECRET` e `ANTHROPIC_API_KEY_DEV` aparecem mascarados ou omitidos
