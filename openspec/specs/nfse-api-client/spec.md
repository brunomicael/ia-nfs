# nfse-api-client Specification

## Purpose
Falar com a API Nacional da NFS-e somente em Produção Restrita, com o certificado do contribuinte, devolvendo resultados que o restante do sistema entende.

## Requirements

### Requirement: Somente Produção Restrita
O cliente SHALL usar a URL de `NFSE_BASE_URL` e MUST recusar, na criação, qualquer host de produção do domínio nacional da NFS-e, e a URL de produção MUST NOT existir no código.

#### Scenario: Host de produção
- **WHEN** `NFSE_BASE_URL` aponta para um host de produção
- **THEN** a inicialização falha com erro explícito

#### Scenario: Host restrito
- **WHEN** `NFSE_BASE_URL` aponta para o host de Produção Restrita
- **THEN** o cliente é criado normalmente

### Requirement: mTLS com o certificado do contribuinte
Toda requisição à API SHALL usar TLS mútuo com o certificado A1 do contribuinte, mantido apenas em memória e nunca gravado em disco comum.

#### Scenario: Servidor que exige certificado
- **WHEN** o cliente conecta a um servidor que exige certificado de cliente
- **THEN** a conexão é aceita com o certificado do contribuinte e recusada sem ele

### Requirement: Operações usadas
O cliente SHALL oferecer consulta da existência da DPS (`HEAD /dps/{id}`), recuperação da chave pela DPS (`GET /dps/{id}`), envio da DPS assinada (`POST /nfse`, com o XML compactado e codificado) e leitura da NFS-e pela chave (`GET /nfse/{chave}`).

#### Scenario: Envio da DPS
- **WHEN** uma DPS assinada é enviada
- **THEN** o corpo contém o XML compactado e codificado e a requisição usa o certificado do contribuinte

### Requirement: Resultados legíveis
O cliente SHALL traduzir as respostas em resultado autorizado (com chave e XML da NFS-e), rejeitado (lista de códigos e descrições), não autorizado (401/403) ou indisponível (rede, tempo esgotado, 5xx), aceitando variações de capitalização dos campos da resposta.

#### Scenario: Autorização
- **WHEN** a API devolve a chave de acesso e o XML da NFS-e
- **THEN** o resultado é autorizado com a chave e o XML descompactado

#### Scenario: Rejeição
- **WHEN** a API devolve uma lista de erros com código e descrição
- **THEN** o resultado é rejeitado com todos os códigos e descrições

#### Scenario: Servidor indisponível
- **WHEN** a requisição expira ou a API responde 5xx
- **THEN** o resultado é indisponível e distinguível de uma rejeição

### Requirement: Retentativa com recuo
Falhas transitórias SHALL ser retentadas com recuo crescente e limite de tentativas, e MUST NOT ser retentadas as rejeições nem as respostas 401/403.

#### Scenario: Queda e recuperação
- **WHEN** a primeira tentativa falha por rede e a segunda é bem-sucedida
- **THEN** o resultado final é o da segunda tentativa

#### Scenario: Rejeição
- **WHEN** a API rejeita a DPS
- **THEN** não há nova tentativa
