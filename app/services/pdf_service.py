"""Geração do Termo de Responsabilidade em PDF.

O Termo é gerado com hash SHA-256 do próprio PDF para garantir integridade
(critério de aceite "Termo PDF com hash de integridade").
"""
from __future__ import annotations

import hashlib
import io
from datetime import datetime

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_termo_pdf(
    patrimonio: str,
    modelo: str,
    dominio: str,
    colaborador_nome: str,
    colaborador_email: str,
    departamento: str,
) -> tuple[bytes, str]:
    """Gera o PDF do Termo de Responsabilidade e devolve (bytes, hash_sha256)."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, rightMargin=25 * mm, leftMargin=25 * mm, topMargin=25 * mm, bottomMargin=25 * mm)
    styles = getSampleStyleSheet()
    title = styles["Title"]
    body = styles["BodyText"]
    body.fontSize = 11
    body.leading = 15

    story = [
        Paragraph("Termo de Responsabilidade — Equipamento", title),
        Spacer(1, 6 * mm),
        Paragraph(
            f"<b>Data:</b> {datetime.now().strftime('%d/%m/%Y %H:%M')}<br/>"
            f"<b>Domínio:</b> {dominio}<br/>"
            f"<b>Patrimônio:</b> {patrimonio}<br/>"
            f"<b>Equipamento:</b> {modelo or '—'}",
            body,
        ),
        Spacer(1, 6 * mm),
        Paragraph(
            "Declaro que recebi o equipamento acima identificado em perfeitas condições de uso, "
            "comprometendo-me a utilizá-lo exclusivamente para as atividades da empresa, zelando "
            "pela sua conservação e comunicando imediatamente qualquer defeito, extravio ou dano.",
            body,
        ),
        Spacer(1, 6 * mm),
        Paragraph(
            f"<b>Colaborador:</b> {colaborador_nome}<br/>"
            f"<b>E-mail:</b> {colaborador_email}<br/>"
            f"<b>Departamento:</b> {departamento or '—'}",
            body,
        ),
        Spacer(1, 18 * mm),
        Paragraph("_________________________________________", body),
        Paragraph("Assinatura do Colaborador", body),
    ]
    doc.build(story)
    data = buf.getvalue()
    return data, _sha256(data)
