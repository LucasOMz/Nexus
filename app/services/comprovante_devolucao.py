"""Comprovante de devolução em PDF: o que a pessoa entregou e em que estado."""
from __future__ import annotations

from datetime import datetime

from app.models.desligamento import Desligamento, DesligamentoItem
from app.services import desligamentos, pdf_relatorio
from app.services.funcionarios_ad import FUSO, utc

COLUNAS = [pdf_relatorio.Coluna("Patrimônio", forte=True), *(pdf_relatorio.Coluna(c) for c in (
    "Equipamento", "Nº de série", "Recebido em", "Estado"))]


def quando(valor: datetime | None) -> str:
    return utc(valor).astimezone(FUSO).strftime("%d/%m/%Y às %H:%M") if valor else "—"


def estado(i: DesligamentoItem) -> str:
    if i.situacao == "faltando":
        return "Não devolvido"
    if i.situacao == "fora":
        return "Já não estava com a pessoa"
    faltou = [a["rotulo"] for a in i.acessorios if not a["ok"] and not a.get("chave")]
    base = f"Com dano: {i.observacao}" if i.situacao == "dano" else "Em ordem" + (f". {i.observacao}" if i.observacao else "")
    pendente = desligamentos.falta_no_aparelho(i)
    return (base + (f" (não conferido em ordem: {', '.join(faltou)})" if faltou else "")
            + (f". Falta: {', '.join(pendente)}" if pendente else ""))


def gerar(p: Desligamento, empresa: str | None) -> bytes:
    linhas = [(i.patrimonio or "—", i.nome, i.numero_serie or "—",
               quando(i.conferido_em) if i.situacao in ("devolvido", "dano") else "—", estado(i)) for i in p.itens]
    pessoa = " · ".join(x for x in (p.nome, f"matrícula {p.matricula}" if p.matricula else None, p.departamento,
                                    p.planta.nome, f"saída em {quando(p.saida_em)}" if p.saida_em else None) if x)
    faltam = sum(i.situacao == "faltando" for i in p.itens)
    fim = f"{faltam} sem devolução." if faltam else "Nenhum equipamento pendente."
    if p.justificativa:
        fim += f" Justificativa da TI: {p.justificativa}"
    recebeu = list(dict.fromkeys(i.conferido_por.nome for i in p.itens if i.conferido_por)) or (
        [p.encerrado_por.nome] if p.encerrado_por else [])
    notas = [("Situação", fim), ("Aberto por", p.aberto_por.nome if p.aberto_por else "—"),
             ("Recebido por", ", ".join(recebeu) or "—"), ("Concluído em", quando(p.encerrado_em))]
    return pdf_relatorio.gerar(f"Comprovante de devolução nº {p.id}", pessoa, COLUNAS, linhas, empresa=empresa,
                               deitada=False, sem_tabela=True, notas=notas)
