"""SNMP de impressora: leitura de contador, suprimento e status.

O agente do Nexus roda em computador; impressora não instala agente. Este módulo conversa direto
com a impressora pelo protocolo que ela já fala — SNMP — e traz o que o
cadastro não tem: **contador real, nível de tonner e alarme ativo**.

Transforma o inventário de impressoras de cadastro em monitoramento.

## Por que a interpretação é separada da rede

Ler SNMP exige uma biblioteca externa e uma impressora acessível. As duas
coisas tornam o teste impossível sem infraestrutura. Por isso a **tradução**
(oid → campo) é uma função pura: dá para testar com respostas reais capturadas
de várias marcas, sem tocar na rede.

O transporte (`coletar`) é a única parte que precisa de rede — e falha com
mensagem clara quando a biblioteca não está instalada.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from typing import Any

# ---------------------------------------------------------------------------
# OIDs padrão (RFC 3805 - Printer MIB), que a maioria das impressoras de rede
# responde. Muitas também expõem OIDs próprios da marca; estes são o mínimo
# comum.
# ---------------------------------------------------------------------------
OIDS = {
    # Identificação
    "modelo": "1.3.6.1.2.1.25.3.2.1.3.1",            # hrDeviceDescr
    "nome": "1.3.6.1.2.1.43.5.1.1.16.1",             # prtGeneralPrinterName
    "numero_serie": "1.3.6.1.2.1.43.5.1.1.17.1",     # prtGeneralSerialNumber
    # Estado
    "status": "1.3.6.1.2.1.25.3.2.1.5.1",            # hrDeviceStatus
    "status_prt": "1.3.6.1.2.1.43.5.1.1.1.1",        # prtGeneralPrinterStatus
    # Contador de páginas
    "contador": "1.3.6.1.2.1.43.10.2.1.4.1.1",       # prtMarkerLifeCount
    # Suprimentos — nível, capacidade e descrição do primeiro cartucho.
    # As impressoras expõem um índice por suprimento (.1.1, .1.2, ...).
    "suprimento_nivel": "1.3.6.1.2.1.43.11.1.1.9.1.1",
    "suprimento_max": "1.3.6.1.2.1.43.11.1.1.8.1.1",
    "suprimento_desc": "1.3.6.1.2.1.43.11.1.1.6.1.1",
}

# Prefixo para varrer TODOS os suprimentos (tonner, cilindro, manutenção).
PREFIXO_SUPRIMENTOS = "1.3.6.1.2.1.43.11.1.1"

# `hrDeviceStatus` (HR MIB).
STATUS_DEVICE = {
    1: "desconhecido", 2: "rodando", 3: "aviso", 4: "teste", 5: "parado",
}

# Nível de suprimento: a MIB usa -3 como "desconhecido" e -2 como "sem limite".
NIVEL_DESCONHECIDO = -3
NIVEL_SEM_LIMITE = -2
NIVEL_VAZIO = -1


def _inteiro(valor: Any) -> int | None:
    """SNMP devolve ora int, ora string, ora bytes — normaliza."""
    if valor is None:
        return None
    if isinstance(valor, bool):
        return int(valor)
    if isinstance(valor, int):
        return valor
    if isinstance(valor, bytes):
        valor = valor.decode("utf-8", "ignore")
    texto = str(valor).strip()
    if not texto:
        return None
    try:
        return int(texto)
    except ValueError:
        try:
            return int(float(texto))
        except ValueError:
            return None


def _texto(valor: Any) -> str | None:
    if valor is None:
        return None
    if isinstance(valor, bytes):
        valor = valor.decode("utf-8", "ignore")
    texto = str(valor).strip().strip('"')
    return texto or None


def percentual_suprimento(nivel: int | None, capacidade: int | None) -> float | None:
    """Nível do tonner em porcentagem.

    A MIB é confusa de propósito: `-3` é desconhecido, `-2` é "sem limite" e
    `-1` é vazio. Tratar isso como número daria barrinha de -1%, então cada
    código especial tem seu significado.
    """
    if nivel is None:
        return None
    if nivel == NIVEL_VAZIO:
        return 0.0
    if nivel in (NIVEL_DESCONHECIDO, NIVEL_SEM_LIMITE):
        return None
    if capacidade is None or capacidade <= 0:
        return None
    return round(max(0.0, min(100.0, nivel / capacidade * 100)), 1)


def classificar_suprimento(pct: float | None, limite: int = 25) -> str:
    """Faixa do suprimento — o que dispara (ou não) o alerta."""
    if pct is None:
        return "desconhecido"
    if pct <= 0:
        return "vazio"
    if pct > limite:
        return "ok"
    if pct <= 10:
        return "critico"
    return "atencao"


def mapear(respostas: dict[str, Any]) -> dict[str, Any]:
    """Traduz as respostas SNMP nos campos da impressora.

    Aceita as chaves `respostas` (nome do campo) OU os próprios OIDs — assim
    serve tanto para o teste com dados nomeados quanto para a resposta crua.
    """
    def pegar(campo: str) -> Any:
        if campo in respostas:
            return respostas[campo]
        oid = OIDS.get(campo)
        return respostas.get(oid) if oid else None

    nivel = _inteiro(pegar("suprimento_nivel"))
    capacidade = _inteiro(pegar("suprimento_max"))
    pct = percentual_suprimento(nivel, capacidade)

    status_num = _inteiro(pegar("status"))
    status = STATUS_DEVICE.get(status_num) if status_num is not None else None

    return {
        "modelo": _texto(pegar("modelo")),
        "nome": _texto(pegar("nome")),
        "numero_serie": _texto(pegar("numero_serie")),
        "contador": _inteiro(pegar("contador")),
        "status": status,
        "status_codigo": status_num,
        "suprimento": {
            "descricao": _texto(pegar("suprimento_desc")),
            "nivel": nivel,
            "capacidade": capacidade,
            "percentual": pct,
            "situacao": classificar_suprimento(pct),
        },
        # Se veio alguma resposta, a impressora falou SNMP.
        "respondeu": any(v is not None for v in respostas.values()),
    }


def extrair_suprimentos(pares: list[tuple[str, Any]]) -> list[dict]:
    """Separa TODOS os suprimentos de uma varredura.

    A MIB indexa por `...43.11.1.1.<campo>.<índice>.<sub>`. Uma impressora
    costuma ter vários: tonner preto, ciano, magenta, amarelo, cilindro, caixa
    de manutenção. Olhar só o primeiro perderia a cor que acabou.
    """
    por_indice: dict[str, dict[str, Any]] = {}
    campos = {"9": "nivel", "8": "capacidade", "6": "descricao", "5": "tipo"}

    for oid, valor in pares:
        if not oid.startswith(PREFIXO_SUPRIMENTOS):
            continue
        resto = oid[len(PREFIXO_SUPRIMENTOS) + 1:].split(".")
        if len(resto) < 2:
            continue
        campo = campos.get(resto[0])
        if campo is None:
            continue
        # A MIB termina com <indice_do_marcador>.<indice_do_suprimento>:
        # e o ULTIMO que identifica a cor. Usar o do meio juntava todos os
        # cartuchos num so.
        indice = resto[-1]
        por_indice.setdefault(indice, {})[campo] = valor

    saida = []
    for indice, dados in sorted(por_indice.items()):
        nivel = _inteiro(dados.get("nivel"))
        capacidade = _inteiro(dados.get("capacidade"))
        pct = percentual_suprimento(nivel, capacidade)
        saida.append({
            "indice": indice,
            "descricao": _texto(dados.get("descricao")),
            "tipo": _inteiro(dados.get("tipo")),
            "nivel": nivel,
            "capacidade": capacidade,
            "percentual": pct,
            "situacao": classificar_suprimento(pct),
        })
    return saida


def categoria_suprimento(item: dict) -> str:
    tipo = item.get("tipo")
    nome = unicodedata.normalize("NFKD", item.get("descricao") or "")
    nome = "".join(c for c in nome.lower() if not unicodedata.combining(c))
    if tipo in (4, 8, 14) or re.search(r"\b(waste|residuos?|residual|coletor[ae]?|descarte)\b", nome):
        return "residuos"
    if tipo in (5, 6):
        return "tinta"
    if tipo in (3, 21):
        return "toner"
    if tipo in (None, 1, 2) and not re.search(
        r"\b(drum|cilindro|fuser|fusor[ae]?|transfer|transferencia|developer|revelador|maintenance|manutencao|ink|tinta|ribbon|fita)\b", nome,
    ):
        cor = r"(cyan|ciano|magenta|yellow|amarelo|black|preto)"
        if re.search(r"\btonn?ers?\b", nome) or re.fullmatch(cor, nome.strip()) or (
            re.search(r"\b(cartridge|cartucho)\b", nome) and re.search(rf"\b{cor}\b", nome)
        ):
            return "toner"
    return "peca"


def alertas_de_suprimento(
    suprimentos: list[dict], limite: int = 25, alertar_pecas: bool = True,
) -> list[dict]:
    """Quais suprimentos merecem aviso — e com que urgência.

    Só alerta o que é acionável: 'vazio' e 'critico' pedem compra; 'atencao'
    pede atenção; 'desconhecido' não vira alarme falso.
    """
    ordem = {"vazio": 0, "critico": 1, "atencao": 2}
    alertas = []
    for s in suprimentos:
        categoria = categoria_suprimento(s)
        s["categoria"] = categoria
        if categoria == "residuos" and s.get("nivel") == NIVEL_VAZIO:
            # Na Printer-MIB, -1 não informa o espaço livre do receptáculo.
            s["percentual"] = None
        s["situacao"] = classificar_suprimento(s.get("percentual"), limite)
        if categoria == "peca" and not alertar_pecas and s["situacao"] in ordem:
            s["situacao"] = "sem_alerta"
        if s["situacao"] not in ordem:
            continue
        percentual = s["percentual"]
        if categoria == "residuos":
            mensagem = ("Coletor de resíduos cheio — providencie a troca."
                        if percentual <= 0 else f"Coletor de resíduos com {percentual}% de espaço livre.")
        elif categoria == "peca":
            mensagem = f"Peça com {percentual}% de vida útil restante."
        else:
            mensagem = f"{'Toner' if categoria == 'toner' else 'Tinta'} com {percentual}% restante."
        alertas.append({
            "indice": s.get("indice"),
            "categoria": categoria,
            "descricao": s.get("descricao") or f"Suprimento {s.get('indice')}",
            "percentual": s["percentual"],
            "situacao": s["situacao"],
            "gravidade": {"vazio": "alta", "critico": "alta", "atencao": "media"}[s["situacao"]],
            "mensagem": mensagem,
        })
    return sorted(alertas, key=lambda a: ordem[a["situacao"]])


def estimar_duracao(
    percentual: float | None,
    contador_atual: int | None,
    contador_anterior: int | None,
    dias_entre_leituras: int | None,
) -> dict[str, Any]:
    """Quanto tempo o suprimento ainda dura, pelo ritmo real de impressão.

    Isto é o que evita ficar sem tonner: a **porcentagem sozinha não diz
    quando acaba**. 20% numa impressora de 50 páginas/dia dura semanas; numa
    de 5.000 páginas/dia dura horas.
    """
    if percentual is None or percentual <= 0:
        return {"aplicavel": False, "motivo": "sem percentual utilizável"}
    # is None e nao truthiness: contador 0 e legitimo - impressora nova
    # comeca em zero, e descartar isso perderia justamente as novas.
    if contador_atual is None or contador_anterior is None or not dias_entre_leituras:
        return {"aplicavel": False, "motivo": "sem histórico de contador"}
    if contador_atual <= contador_anterior or dias_entre_leituras <= 0:
        return {"aplicavel": False, "motivo": "sem consumo no período"}

    paginas = contador_atual - contador_anterior
    por_dia = paginas / dias_entre_leituras
    if por_dia <= 0:
        return {"aplicavel": False, "motivo": "sem consumo no período"}

    # Quanto do suprimento aquele consumo gastou, e o que resta.
    dias_restantes = (percentual / 100) * dias_entre_leituras * (100 / max(0.01, 100 - percentual)) \
        if percentual < 100 else 0
    # Cálculo direto, mais legível: se consumiu X páginas para cair para P%,
    # então cada 1% dura (páginas / (100 - P)) dias por ponto.
    consumido_pct = max(0.01, 100 - percentual)
    paginas_por_ponto = paginas / consumido_pct
    paginas_restantes = paginas_por_ponto * percentual
    dias_restantes = paginas_restantes / por_dia

    return {
        "aplicavel": True,
        "paginas_por_dia": round(por_dia, 1),
        "paginas_restantes_estimadas": int(paginas_restantes),
        "dias_restantes": int(dias_restantes),
        "situacao": (
            "urgente" if dias_restantes <= 7
            else "atencao" if dias_restantes <= 30
            else "tranquilo"
        ),
    }


# ---------------------------------------------------------------------------
# Transporte — a única parte que precisa de rede.
# ---------------------------------------------------------------------------
class SNMPIndisponivel(RuntimeError):
    """A biblioteca de SNMP não está instalada."""


def disponivel() -> bool:
    try:
        import pysnmp  # noqa: F401
    except ImportError:
        return False
    return True


def coletar(
    host: str, comunidade: str = "public", timeout_s: int = 3, *,
    somente_contador: bool = False, tentativas: int = 1,
) -> dict[str, Any]:
    """Consulta a impressora por SNMP.

    Sem a biblioteca instalada, falha com instrução — em vez de dizer apenas
    'erro'. A interpretação (`mapear`) funciona sem ela.
    """
    if not disponivel():
        raise SNMPIndisponivel(
            "O suporte a SNMP precisa da biblioteca pysnmp. "
            "Instale com: pip install pysnmp"
        )

    import asyncio

    from pysnmp.hlapi.v3arch.asyncio import (  # type: ignore
        CommunityData,
        ContextData,
        ObjectIdentity,
        ObjectType,
        SnmpEngine,
        UdpTransportTarget,
        get_cmd,
    )

    async def _consultar() -> dict[str, Any]:
        engine = SnmpEngine()
        alvo = await UdpTransportTarget.create((host, 161), timeout=timeout_s, retries=tentativas)

        respostas: dict[str, Any] = {}
        oids = {"contador": OIDS["contador"]} if somente_contador else OIDS
        for nome, oid in oids.items():
            erro, _, _, var = await get_cmd(
                engine, CommunityData(comunidade, mpModel=1), alvo, ContextData(),
                ObjectType(ObjectIdentity(oid)),
            )
            if erro or not var:
                continue
            valor = var[0][1]
            texto = str(valor)
            # 'No Such Instance' é a impressora dizendo que não tem esse OID.
            if "No Such" in texto or "No more" in texto:
                continue
            respostas[nome] = valor
        return respostas

    return mapear(asyncio.run(_consultar()))


def carimbo() -> str:
    return datetime.now(timezone.utc).isoformat()


def varrer_suprimentos(endereco: str, comunidade: str = "public", timeout_s: int = 4) -> list[tuple[str, Any]]:
    """Percorre a tabela de suprimentos da impressora (SNMP walk).

    Um `get` só traria o primeiro cartucho — numa colorida, o ciano vazio
    ficaria invisível. A varredura traz todos.

    Devolve pares `(oid, valor)` — a tradução fica com `extrair_suprimentos`,
    que é pura e testável.
    """
    pares, _ = _ler_tabela_suprimentos(endereco, comunidade, timeout_s, confirmar_comunicacao=False)
    return pares


def monitorar_suprimentos(
    endereco: str, comunidade: str = "public", *, timeout_s: int = 3, tentativas: int = 1,
) -> tuple[list[dict], bool]:
    """Lê os níveis e confirma a resposta SNMP mesmo sem tabela de suprimentos."""
    pares, respondeu = _ler_tabela_suprimentos(
        endereco, comunidade, timeout_s, confirmar_comunicacao=True, tentativas=tentativas,
    )
    return extrair_suprimentos(pares), respondeu


def _ler_tabela_suprimentos(
    endereco: str, comunidade: str, timeout_s: int, *, confirmar_comunicacao: bool, tentativas: int = 1,
) -> tuple[list[tuple[str, Any]], bool]:
    if not disponivel():
        raise SNMPIndisponivel(
            "O suporte a SNMP precisa da biblioteca pysnmp. "
            "Instale com: pip install pysnmp"
        )

    import asyncio

    from pysnmp.hlapi.v3arch.asyncio import (  # type: ignore
        CommunityData,
        ContextData,
        ObjectIdentity,
        ObjectType,
        SnmpEngine,
        UdpTransportTarget,
        get_cmd,
        walk_cmd,
    )

    async def _varrer() -> tuple[list[tuple[str, Any]], bool]:
        engine = SnmpEngine()
        try:
            alvo = await UdpTransportTarget.create((endereco, 161), timeout=timeout_s, retries=tentativas)
            auth = CommunityData(comunidade, mpModel=1)
            contexto = ContextData()
            pares: list[tuple[str, Any]] = []
            respondeu = False
            iterator = walk_cmd(
                engine, auth, alvo, contexto, ObjectType(ObjectIdentity(PREFIXO_SUPRIMENTOS)),
                lexicographicMode=False,
            )
            try:
                prazo = max(10, timeout_s * (tentativas + 1)) if confirmar_comunicacao else None
                async with asyncio.timeout(prazo):
                    async for erro, erro_mib, _, var_binds in iterator:
                        if erro:
                            break
                        respondeu = True
                        if not erro_mib:
                            pares.extend((str(nome), valor) for nome, valor in var_binds)
            except TimeoutError:
                pass
            finally:
                await iterator.aclose()

            if confirmar_comunicacao and not respondeu:
                # sysUpTime.0 confirma comunicação sem depender da Printer MIB.
                erro, _, _, _ = await get_cmd(
                    engine, auth, alvo, contexto, ObjectType(ObjectIdentity("1.3.6.1.2.1.1.3.0")),
                )
                respondeu = not erro
            return pares, respondeu
        finally:
            engine.close_dispatcher()

    return asyncio.run(_varrer())
