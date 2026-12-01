# client-registry Specification

## Purpose
Manter os clientes do escritório, seus contatos autorizados a solicitar e os modelos de nota, com validação de dados fiscais e histórico preservado.

## Requirements

### Requirement: Cadastro de clientes
O gestor SHALL poder criar, consultar, editar e desativar clientes do seu escritório, e o sistema MUST isolar os dados por `tenant_id`.

#### Scenario: Criar cliente
- **WHEN** o gestor envia dados válidos em `POST /clients`
- **THEN** o cliente é criado com `opcao_ibs_cbs = nao_informado` quando não informada e a resposta é 201

#### Scenario: Desativar cliente
- **WHEN** o gestor desativa um cliente
- **THEN** `situacao` passa a `inativo` e o registro permanece consultável

### Requirement: Validação de CNPJ
O sistema MUST aceitar apenas CNPJ com 14 dígitos e dígitos verificadores corretos, armazenado sem máscara, e SHALL impedir dois clientes com o mesmo CNPJ no escritório.

#### Scenario: CNPJ com máscara
- **WHEN** o CNPJ `11.222.333/0001-81` é informado
- **THEN** é gravado como `11222333000181`

#### Scenario: CNPJ inválido
- **WHEN** o CNPJ tem dígitos verificadores incorretos
- **THEN** a resposta é 422 e nada é gravado

#### Scenario: CNPJ duplicado
- **WHEN** outro cliente do mesmo escritório já usa o CNPJ
- **THEN** a resposta é 409

### Requirement: Campos fiscais do cliente
O sistema SHALL exigir razão social, regime tributário (`simples_nacional`, `lucro_presumido`, `lucro_real` ou `mei`), código IBGE do município com 7 dígitos e UF válida.

#### Scenario: Município inválido
- **WHEN** `municipio_ibge` não tem 7 dígitos
- **THEN** a resposta é 422

### Requirement: Contatos autorizados
O gestor SHALL cadastrar contatos por cliente com telefone normalizado para E.164 e indicador `autorizado_a_solicitar`, e o sistema MUST impedir o mesmo telefone em dois contatos do escritório.

#### Scenario: Telefone com máscara
- **WHEN** o telefone `(31) 99999-9999` é informado
- **THEN** é gravado como `+5531999999999`

#### Scenario: Telefone já cadastrado
- **WHEN** o telefone já pertence a outro contato do escritório
- **THEN** a resposta é 409

#### Scenario: Telefone inválido
- **WHEN** o telefone não pode ser normalizado
- **THEN** a resposta é 422

### Requirement: Perfis de nota
O gestor SHALL cadastrar um ou mais perfis por cliente com nome, ao menos uma palavra-chave, código de serviço nacional, descrição padrão e alíquota de ISS entre 0 e 5 (percentual), e MAY informar código de tributação municipal, NBS, retenção, tomador padrão, código de atividade do Simples Nacional (`cAtivSN`, 2 dígitos) e classificação tributária do IBS/CBS (`cClassTrib`, 6 dígitos).

#### Scenario: Perfil completo
- **WHEN** o gestor cadastra um perfil com todos os campos obrigatórios
- **THEN** o perfil é criado como ativo

#### Scenario: Campo obrigatório ausente
- **WHEN** o perfil não tem `cod_servico_nacional`
- **THEN** a resposta é 422

#### Scenario: Alíquota fora da faixa
- **WHEN** `aliquota_iss` é maior que 5
- **THEN** a resposta é 422

#### Scenario: Códigos da prévia CBS/IBS
- **WHEN** o gestor informa `cAtivSN` "01" e `cClassTrib` "000001"
- **THEN** o perfil guarda os dois códigos

#### Scenario: Código fora do formato
- **WHEN** `cClassTrib` tem 5 dígitos ou `cAtivSN` tem letras
- **THEN** a resposta é 422 com a mensagem do campo

### Requirement: Isolamento entre escritórios
O sistema SHALL NOT expor nem alterar clientes, contatos ou perfis de outro `tenant_id`.

#### Scenario: Acesso a cliente de outro escritório
- **WHEN** o gestor solicita um cliente de outro `tenant_id`
- **THEN** a resposta é 404

### Requirement: Auditoria dos cadastros
Toda criação, edição e desativação de cliente, contato ou perfil MUST gerar um registro em `audit_logs` com o autor, a ação e a entidade.

#### Scenario: Cliente criado
- **WHEN** um cliente é criado
- **THEN** existe um `audit_logs` com `actor` igual ao usuário, `acao` de criação e `entidade = clients`

### Requirement: Painel de cadastros
O painel SHALL oferecer telas para listar, criar e editar clientes, contatos e perfis, exibindo erros de validação em português.

#### Scenario: Erro de validação no formulário
- **WHEN** o gestor envia um CNPJ inválido pelo formulário
- **THEN** o formulário é reexibido com a mensagem de erro e os demais dados preservados

### Requirement: Dados de teste
O repositório SHALL fornecer `scripts/seed.py` que cria, de forma idempotente, 1 escritório, 1 gestor, 1 operador, 5 clientes e perfis de teste.

#### Scenario: Seed executado duas vezes
- **WHEN** `scripts/seed.py` roda duas vezes
- **THEN** não há registros duplicados

### Requirement: Dados fictícios para a prévia CBS/IBS
O seed de desenvolvimento SHALL preencher dados fictícios para demonstrar a prévia em ao menos um cliente do Simples: `cAtivSN` e `cClassTrib` válidos no catálogo da versão fixada, opção de IBS/CBS e alíquotas efetivas da competência corrente. Esses dados MUST ser marcados como fictícios e MUST NOT ser usados como dados reais de clientes.

#### Scenario: Seed de desenvolvimento
- **WHEN** o seed roda em `APP_ENV=dev`
- **THEN** o primeiro cliente tem perfil com `cAtivSN`/`cClassTrib` e alíquotas efetivas fictícias da competência corrente

### Requirement: Procuração e prontidão no cadastro do cliente
O detalhe do cliente no painel SHALL exibir a procuração e a seção de prontidão por fase, e o gestor MUST poder editar a procuração a partir dele.

#### Scenario: Detalhe do cliente
- **WHEN** o gestor abre o cliente no painel
- **THEN** vê a situação da procuração e o checklist por fase com os itens faltando

#### Scenario: Desativar cliente
- **WHEN** o cliente é desativado
- **THEN** a procuração e o histórico permanecem consultáveis e o cliente deixa de aparecer na matriz de prontidão
