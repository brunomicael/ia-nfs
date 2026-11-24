# nfse-signing Specification

## Purpose
Usar o certificado A1 do contribuinte com segurança e assinar a DPS exatamente como o gestor a aprovou.

## Requirements

### Requirement: Certificado fora do banco, do código e dos logs
O certificado A1 (`.pfx`) SHALL ficar em diretório montado somente leitura (`CERTS_DIR`), a senha MUST vir de arquivo de segredo ou variável de ambiente, `client_credentials` SHALL guardar apenas a referência e a validade, e nenhum conteúdo do certificado ou da senha MUST aparecer em log, auditoria ou resposta.

#### Scenario: Cadastro do certificado
- **WHEN** um certificado é cadastrado para um cliente
- **THEN** `client_credentials` contém a referência e a validade, e o banco não contém o `.pfx` nem a senha

#### Scenario: Falha de leitura
- **WHEN** a senha está errada
- **THEN** o erro informado não contém a senha nem o conteúdo do arquivo

### Requirement: Certificado vencido, ausente ou ilegível bloqueia o uso
O sistema SHALL recusar usar certificado vencido, ausente, ilegível ou de credencial inativa, informando o motivo, e MUST NOT assinar nem transmitir com ele.

#### Scenario: Certificado vencido
- **WHEN** a validade do certificado já passou
- **THEN** a obtenção do certificado falha com o motivo "certificado vencido"

#### Scenario: Cliente sem credencial
- **WHEN** o cliente não tem credencial ativa
- **THEN** a obtenção falha com o motivo "sem certificado cadastrado"

### Requirement: Cadastro conferindo o titular
O script de cadastro SHALL conferir que o CNPJ do certificado é o do cliente e MUST exigir a opção `--procurador` quando for diferente, registrando essa escolha na auditoria.

#### Scenario: CNPJ diferente sem procurador
- **WHEN** o CNPJ do certificado difere do cliente e `--procurador` não foi informado
- **THEN** o cadastro é recusado e nada é gravado

### Requirement: Assinatura da DPS aprovada
O sistema SHALL assinar o elemento `infDPS` (referência por `Id`, XMLDSig envelopada, RSA-SHA256, canonicalização C14N) e MUST assinar somente o XML cujo hash coincida com o `payload_snapshot` da aprovação, e a DPS assinada SHALL continuar válida nos XSDs oficiais.

#### Scenario: Assinatura válida
- **WHEN** uma DPS aprovada é assinada
- **THEN** a assinatura verifica com o certificado e a DPS assinada valida no XSD

#### Scenario: Rascunho alterado após a aprovação
- **WHEN** o XML atual difere do aprovado
- **THEN** nada é assinado e a emissão é recusada por aprovação inválida

#### Scenario: Adulteração
- **WHEN** um byte do conteúdo assinado é alterado
- **THEN** a verificação da assinatura falha
