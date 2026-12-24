# Software e licenças

Mostra os programas instalados nos computadores e compara com as licenças que a
empresa comprou. A lista de instalados vem do [agente](agente.md).

## Como começar

1. **Cadastre o programa** e os **padrões de reconhecimento** dele.
2. **Cadastre a licença**, com a quantidade comprada.
3. **Atribua a licença** às máquinas ou às pessoas que podem usar.
4. Veja o resultado em **Conformidade**.

## Padrões de reconhecimento

O nome instalado quase nunca é igual ao da nota fiscal. O padrão diz ao Nexus o
que procurar:

| Padrão | Encontra |
| --- | --- |
| `office 2021` | Qualquer nome que tenha esse trecho |
| `microsoft office*2021` | *Microsoft Office LTSC Professional Plus 2021* |

O `*` vale por qualquer texto. Maiúsculas e acentos não fazem diferença. Mudar o
padrão atualiza o resultado na hora.

> Evite padrões curtos demais, como `office`: eles pegam programas que não têm
> relação. Cada nome instalado conta para um programa só, o primeiro que combinar.

## O que cada situação significa

| Situação | Significado |
| --- | --- |
| **Conforme** | Tudo o que está instalado tem licença atribuída |
| **Excedente** | Há mais instalações do que licenças atribuídas |
| **Sem licença** | Está instalado e nenhuma licença foi atribuída |
| **Ocioso** | Há licença comprada e sem uso |
| **Proibido** | A empresa vetou o programa, e ele está instalado |

> **Comprar não basta: é preciso atribuir.** Com 10 licenças compradas, 5
> máquinas usando e nenhuma atribuição, a situação é **Sem licença**.

Programas instalados que ninguém cadastrou não entram na conformidade. Eles
aparecem em **Instalados**.

## Por máquina ou por pessoa

Cada licença tem uma forma de contar:

- **Por dispositivo:** conta as máquinas com o programa. É o caso do Office comprado.
- **Por pessoa:** conta as pessoas com licença atribuída. É o caso do Microsoft 365, em que uma pessoa usa dois computadores com uma licença só.

O agente não sabe quem é o dono de cada máquina. Por isso, na contagem por
pessoa, o resultado depende das atribuições registradas.

## Chaves de licença

- A chave é gravada **cifrada** e aparece mascarada, só com os últimos caracteres.
- **Revelar** exige permissão própria, e cada consulta fica na auditoria.
- A chave não aparece em exportações, na busca, nos relatórios nem no histórico.

> ⚠️ A chave que decifra as licenças fica no volume `segredos` e **não vai no
> backup do banco**. Sem ela, as chaves de licença não voltam. Guarde uma cópia,
> como explicado em [Primeiro acesso](../README.md#primeiro-acesso).

## Custos e vencimentos

- **Assinatura** entra como custo mensal. Não é patrimônio e não deprecia.
- Assinaturas e versões de teste que vencem nos próximos **60 dias** aparecem no painel de Software. Elas ainda não geram aviso no sino nem e-mail.
