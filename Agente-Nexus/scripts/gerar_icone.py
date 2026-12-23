"""Gera o ICO multirresolução a partir da marca em PNG do agente."""
from pathlib import Path

from PIL import Image

PASTA = Path(__file__).resolve().parents[1] / "installer"

with Image.open(PASTA / "nexus-256.png") as marca:
    marca.save(
        PASTA / "nexus.ico",
        sizes=[(tamanho, tamanho) for tamanho in (16, 20, 24, 32, 40, 48, 64, 128, 256)],
    )
