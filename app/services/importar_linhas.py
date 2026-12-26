"""Importação das linhas de celular por planilha: prévia sem gravar, depois tudo ou nada."""
from __future__ import annotations

import csv
import io
from datetime import date
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.planta import exigir_planta
from app.models.core import Ativo, Usuario
from app.models.enums import Dominio, StatusAtivo
from app.models.smartphone import AtivoSmartphone, LinhaMovel
from app.services import linhas
from app.services.audit_service import audit
from app.services.conformidade import normalizar
from app.services.importar_ativos import (
    Analise,
    LinhaAnalisada,
    _decimal,
    _texto,
    abrir_csv,
    falta_coluna,
)

MAX_LINHAS = 5000
VALOR_MAX = 100_000

COLUNAS = [
    ("numero", True, "O telefone com DDD. Ex.: `(11) 90000-0000`."),
    ("operadora", True, "O nome da operadora."),
    ("plano", False, "O nome do plano. Ex.: `20 GB`."),
    ("valor_mensal", False, "Quanto custa por mês. Ex.: `49,90`."),
    ("chip_final", False, "Os últimos números do chip (até 6)."),
    ("aparelho", False, "Patrimônio, número de série ou IMEI do celular que está com a linha. Ele precisa já estar cadastrado."),
    ("observacoes", False, "Texto livre."),
]
# Os títulos da planilha que a tela de Linhas exporta também valem.
_TITULOS = {
    **{nome: nome for nome, _, _ in COLUNAS}, "telefone": "numero", "linha": "numero", "valor_por_mes": "valor_mensal", "valor": "valor_mensal",
    "final_do_chip": "chip_final", "chip": "chip_final", "patrimonio": "aparelho", "imei": "aparelho",
}
_TAMANHOS = {"operadora": 80, "plano": 80, "observacoes": 1000}


def modelo_csv() -> str:
    saida = io.StringIO()
    w = csv.writer(saida, delimiter=";", lineterminator="\n")
    w.writerow([nome for nome, _, _ in COLUNAS])
    w.writerow(["(11) 90000-0001", "Operadora A", "20 GB", "49,90", "1234", "SM-0001", ""])
    w.writerow(["(11) 90000-0002", "Operadora A", "5 GB", "29,90", "5678", "", "Chip guardado"])
    return "\ufeff" + saida.getvalue()


def _colunas(cabecalho: list[str]) -> tuple[dict[str, int], list[str]]:
    mapa: dict[str, int] = {}
    ignoradas = []
    for i, titulo in enumerate(cabecalho):
        texto = normalizar(titulo).strip()
        chave = _TITULOS.get(texto.replace(" ", "_"))
        # Na planilha exportada, "Aparelho" é o modelo; quem identifica é o patrimônio ao lado.
        if chave == "aparelho" and texto == "aparelho" and "aparelho" in mapa:
            chave = None
        if chave is None:
            ignoradas += [titulo] if titulo.strip() else []
        elif chave not in mapa:
            mapa[chave] = i
    return mapa, ignoradas


def _aparelhos(db: Session, codigos: set[str], planta_id: int | None) -> dict[str, list[Ativo]]:
    """Os celulares citados, pelo patrimônio, número de série ou IMEI, sem diferença de maiúsculas."""
    achados: dict[str, dict[int, Ativo]] = {}
    lista = sorted(codigos)
    colunas = (Ativo.patrimonio, Ativo.numero_serie, AtivoSmartphone.imei1, AtivoSmartphone.imei2)
    for inicio in range(0, len(lista), 200):
        lote = lista[inicio:inicio + 200]
        q = (select(Ativo, *colunas).outerjoin(AtivoSmartphone, AtivoSmartphone.ativo_id == Ativo.id)
             .where(Ativo.deleted_at.is_(None), Ativo.dominio == Dominio.SMARTPHONE, or_(*(func.lower(c).in_(lote) for c in colunas))))
        if planta_id is not None:
            q = q.where(Ativo.planta_id == planta_id)
        for ativo, *valores in db.execute(q):
            for valor in filter(None, valores):
                achados.setdefault(valor.lower(), {})[ativo.id] = ativo
    return {codigo: list(ativos.values()) for codigo, ativos in achados.items()}


def analisar(conteudo: bytes, db: Session, planta_id: int | None) -> Analise:
    """Lê e confere o arquivo sem gravar nada."""
    a = Analise()
    cabecalho, leitor, a.erro_geral = abrir_csv(conteudo)
    if a.erro_geral:
        return a
    mapa, a.colunas_desconhecidas = _colunas(cabecalho)
    a.colunas_faltando = [nome for nome, obrigatoria, _ in COLUNAS if obrigatoria and nome not in mapa]
    if a.colunas_faltando:
        a.erro_geral = falta_coluna(a.colunas_faltando)
        return a

    brutas = []
    for numero, valores in enumerate(leitor, start=2):
        if any(v.strip() for v in valores):
            brutas.append((numero, {c: _texto(valores[i]) if i < len(valores) else None for c, i in mapa.items()}))
        if len(brutas) > MAX_LINHAS:
            a.erro_geral = f"O arquivo tem mais de {MAX_LINHAS} linhas. Divida em arquivos menores."
            return a

    existentes = set(db.scalars(select(LinhaMovel.numero).where(LinhaMovel.deleted_at.is_(None))))
    aparelhos = _aparelhos(db, {d["aparelho"].lower() for _, d in brutas if d.get("aparelho")}, planta_id)
    com_linha = set(db.scalars(select(LinhaMovel.ativo_id).where(LinhaMovel.deleted_at.is_(None), LinhaMovel.ativo_id.is_not(None))))
    numeros: set[str] = set()
    usados: set[int] = set()
    for posicao, bruto in brutas:
        linha = LinhaAnalisada(numero=posicao)
        a.linhas.append(linha)
        _conferir(linha, bruto, existentes, aparelhos, com_linha, numeros, usados)
    return a


def _conferir(linha: LinhaAnalisada, bruto: dict[str, str | None], existentes: set[str], aparelhos: dict[str, list[Ativo]],
              com_linha: set[int], numeros: set[str], usados: set[int]) -> None:
    dados, erros = linha.dados, linha.erros
    dados.update({c: bruto.get(c) for c in ("operadora", "plano", "observacoes")})
    try:
        dados["numero"] = numero = linhas.limpar_numero(bruto.get("numero") or "")
        if numero in existentes:
            erros.append(f"A linha {linhas.fmt_numero(numero)} já está cadastrada.")
        elif numero in numeros:
            erros.append(f"O número {linhas.fmt_numero(numero)} aparece mais de uma vez no arquivo.")
        numeros.add(numero)
    except ValueError as e:
        erros.append(str(e))
    if not dados["operadora"]:
        erros.append("Falta a operadora.")
    for campo, limite in _TAMANHOS.items():
        if dados[campo] and len(dados[campo]) > limite:
            erros.append(f"O texto de `{campo}` passa de {limite} letras.")
    try:
        valor = _decimal((bruto.get("valor_mensal") or "").replace("R$", ""))
        if valor is not None and not (valor.is_finite() and 0 <= valor <= VALOR_MAX):
            raise ValueError
        dados["valor_mensal"] = None if valor is None else round(valor, 2)
    except ValueError:
        erros.append("O valor por mês não é válido. Exemplo: 49,90.")
    chip = bruto.get("chip_final")
    if chip and not (chip.isascii() and chip.isdigit() and len(chip) <= 6):
        erros.append("O final do chip tem só números, no máximo 6.")
    dados["chip_final"] = chip
    if codigo := bruto.get("aparelho"):
        achados = aparelhos.get(codigo.lower(), [])
        if not achados:
            erros.append(f"O aparelho {codigo} não está cadastrado em Smartphones.")
        elif len(achados) > 1:
            erros.append(f"Mais de um aparelho usa o código {codigo}.")
        elif achados[0].status == StatusAtivo.DESCARTADO:
            erros.append(f"O aparelho {codigo} está descartado e não pode receber linha.")
        elif achados[0].id in com_linha:
            erros.append(f"O aparelho {codigo} já tem uma linha.")
        elif achados[0].id in usados:
            erros.append(f"O aparelho {codigo} aparece mais de uma vez no arquivo.")
        else:
            dados["ativo"] = achados[0]
            usados.add(achados[0].id)


def importar(conteudo: bytes, db: Session, planta_id: int | None, user: Usuario, ip: str | None) -> dict[str, Any]:
    """Confere de novo, faz o backup e grava. Ou entra tudo o que é válido, ou nada."""
    from app.services import backup_service

    analise = analisar(conteudo, db, planta_id)
    if analise.erro_geral or not analise.validas:
        return {"ok": False, "criados": 0, "mensagem": analise.erro_geral or "Nenhuma linha válida para importar."}
    planta = exigir_planta(db, planta_id, "importar linhas")
    try:
        backup_service.criar_backup(motivo="pre-importacao")
    except Exception:  # noqa: BLE001
        return {"ok": False, "criados": 0, "mensagem": "Não foi possível criar o backup antes de importar. Nada foi gravado."}
    try:
        for item in analise.validas:
            dados = dict(item.dados)
            ativo = dados.pop("ativo", None)
            linha = LinhaMovel(**dados, planta_id=ativo.planta_id if ativo else planta, ativo_id=ativo.id if ativo else None, desde=date.today())
            db.add(linha)
            db.flush()
            if ativo:
                audit(db, user, "colocar_linha", "ativo", ativo.id, ip=ip, diff={"linha": linhas.fmt_numero(linha.numero), "linha_id": linha.id})
        audit(db, user, "importar", "linha", None, ip=ip, diff={"criadas": len(analise.validas), "ignoradas": len(analise.invalidas)})
        db.commit()
    except IntegrityError:
        db.rollback()
        return {"ok": False, "criados": 0, "mensagem": "Outra pessoa mudou as linhas agora. Nada foi gravado. Envie o arquivo de novo."}
    return {"ok": True, "criados": len(analise.validas), "ignoradas": len(analise.invalidas)}
