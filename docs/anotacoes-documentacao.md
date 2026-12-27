# Anotações para a documentação

Assuntos que geraram dúvida na implantação e precisam entrar no manual final,
em linguagem simples.

## Senha do banco (`POSTGRES_PASSWORD`)

**O que é:** a senha que o Nexus usa para entrar no banco de dados. Não é a
senha de login de ninguém, e ninguém a digita no dia a dia.

**Por que é obrigatória:** antes havia uma senha padrão, visível no código. Sem
a variável, agora a stack não sobe e mostra um aviso.

**O que colocar:**

| Situação | Valor |
|---|---|
| A variável já existe no Portainer | não mexer |
| Não existe, e o Nexus já estava rodando | `estoque`, o padrão antigo; depois, trocar |
| Instalação nova | senha forte, só com letras e números |

**Onde colocar:** Portainer → **Stacks** → stack do Nexus → **Environment
variables** → **Add an environment variable**. Depois, atualizar a stack.

**Cuidados:**

- O banco guarda a senha de quando foi criado. Mudar só a variável faz o Nexus
  perder o acesso. Os dados continuam lá: basta voltar o valor antigo.
- Para trocar de verdade, seguir a seção 5 de [banco.md](banco.md).
- Guardar a senha junto com a cópia das chaves (volume `segredos`), fora do
  servidor.

## Infraestrutura (inventário novo)

Texto-base em [infraestrutura.md](infraestrutura.md). Falta entrar nos manuais:

- **Operacional:** cadastrar por tipo, portas, racks, mapa da rede e da energia,
  trazer de Computadores.
- **Administrador:** liberar o inventário em Usuários e ligar a descoberta
  automática (SNMP, porta UDP 161).
