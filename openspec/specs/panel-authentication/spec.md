# panel-authentication Specification

## Purpose
Controlar o acesso ao painel e à API de cadastros: apenas usuários autenticados entram, e cada papel só executa as ações que lhe cabem.

## Requirements

### Requirement: Login por e-mail e senha
O sistema SHALL autenticar usuários por e-mail e senha, verificando o hash Argon2 armazenado, e MUST responder com a mesma mensagem genérica para e-mail inexistente e senha incorreta.

#### Scenario: Credenciais válidas
- **WHEN** um usuário envia e-mail e senha corretos em `/panel/login`
- **THEN** uma sessão é criada e o usuário é redirecionado ao painel

#### Scenario: Credenciais inválidas
- **WHEN** o e-mail não existe ou a senha está errada
- **THEN** o login é recusado com a mesma mensagem genérica em ambos os casos e nenhuma sessão é criada

### Requirement: Armazenamento seguro de senhas
O sistema MUST armazenar senhas somente como hash Argon2 e SHALL NOT registrar senhas em log.

#### Scenario: Usuário criado
- **WHEN** um usuário é criado com uma senha
- **THEN** `users.hash_senha` contém um hash Argon2 e nunca a senha em texto

### Requirement: Sessão segura
A sessão SHALL ser mantida em cookie assinado, `HttpOnly` e `SameSite=Lax`, e MUST ser encerrada pelo logout.

#### Scenario: Logout
- **WHEN** o usuário autenticado aciona o logout
- **THEN** a sessão é descartada e o acesso seguinte ao painel exige novo login

### Requirement: Rotas protegidas
Rotas do painel e de cadastros SHALL exigir sessão válida; sem ela, o painel MUST redirecionar ao login e a API JSON MUST responder 401.

#### Scenario: Acesso sem sessão
- **WHEN** uma requisição sem sessão acessa `GET /clients`
- **THEN** a resposta é 401

### Requirement: Papéis
Operações de cadastro SHALL ser permitidas somente ao papel `gestor`; o papel `operador` MUST receber 403.

#### Scenario: Operador tenta cadastrar
- **WHEN** um `operador` autenticado envia `POST /clients`
- **THEN** a resposta é 403 e nada é gravado

### Requirement: Proteção CSRF
Requisições de alteração feitas pelo painel (formulários) MUST conter um token CSRF válido da sessão.

#### Scenario: Formulário sem token
- **WHEN** um formulário do painel é enviado sem token CSRF válido
- **THEN** a resposta é 403 e nada é alterado
