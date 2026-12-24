# Contratos de locação

Equipamento comprado e equipamento alugado são contas diferentes, e o Nexus
trata cada um do seu jeito:

| | Comprado | Locado |
| --- | --- | --- |
| **Custo** | Preço de compra | Mensalidade do contrato |
| **Depreciação** | Sim: 20% ao ano em TI e 10% em impressoras | Não |
| **Aparece no Financeiro como** | Patrimônio | Custo mensal |

Os dois valores nunca são somados: patrimônio e mensalidade são coisas diferentes.

## Cadastrar um contrato

1. Abra **Contratos** e crie um novo.
2. Informe o número, o fornecedor, o início, o fim e o valor mensal.
3. Vincule os equipamentos.

| Tipo | Quando usar |
| --- | --- |
| **Locação** | Existe mensalidade |
| **Comodato** | O equipamento é emprestado, sem mensalidade |
| **Compra** | Lote comprado em um mesmo contrato |

Sem data de fim, o contrato é por prazo indeterminado e não gera aviso de vencimento.

> Ao vincular um equipamento como **locado**, o Nexus apaga o valor e a data de
> compra que estavam na ficha. Confira antes de vincular algo que foi comprado.

## Custo por equipamento

É a mensalidade dividida pelos equipamentos que estão no contrato **hoje**. Se um
deles for devolvido e a mensalidade continuar igual, o custo dos outros sobe.

Retirar um equipamento do contrato só desfaz o vínculo. A devolução ou a baixa
dele é registrada separadamente.

## Aviso de vencimento

| Quando | Aviso |
| --- | --- |
| 90 dias antes | Informativo, no sino |
| 60 dias antes | Informativo, também na tela **Avisos** |
| 30 dias antes | Urgente |
| No dia e depois de vencido | Crítico |

Cada contrato gera **um** aviso, não importa quantos equipamentos tenha.

## Renovar

Use **Renovar** em vez de editar o contrato. Assim a auditoria registra o prazo e
o valor antigos e os novos.

## Comprar um equipamento locado

No contrato, use a opção de compra e informe o valor e a data. O Nexus:

1. muda o equipamento para **comprado**, com o valor pago;
2. tira o equipamento do contrato;
3. começa a depreciar **a partir da data da compra**, e não do início da locação.
