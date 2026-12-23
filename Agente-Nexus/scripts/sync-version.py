"""Synchronize generated platform version declarations from VERSION."""
import argparse
from pathlib import Path
import re

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--check', action='store_true')
args = parser.parse_args()
version = (root / 'VERSION').read_text().strip()
if not re.fullmatch(r'(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)', version):
    raise SystemExit('VERSION precisa conter major.minor.patch')
major, minor, patch = map(int, version.split('.'))
if major > 255 or minor > 255 or patch > 65535:
    raise SystemExit('VERSION excede os limites MSI')
rules = [
    ('src/Program.cs', r'AssemblyFileVersion\("[\d.]+"\)', f'AssemblyFileVersion("{version}.0")'),
    ('installer/Setup.cs', r'AssemblyVersion\("[\d.]+"\)', f'AssemblyVersion("{version}.0")'),
    ('installer/Setup.cs', r'AssemblyFileVersion\("[\d.]+"\)', f'AssemblyFileVersion("{version}.0")'),
    ('installer/InstaladorTeste.cs', r'AssemblyVersion\("[\d.]+"\)', f'AssemblyVersion("{version}.0")'),
    ('installer/InstaladorTeste.cs', r'AssemblyFileVersion\("[\d.]+"\)', f'AssemblyFileVersion("{version}.0")'),
    ('installer/nexus.wxs', r'Version="[\d.]+"', f'Version="{version}"'),
    ('linux/nexus_agent/__init__.py', r'VERSION = "[\d.]+"', f'VERSION = "{version}"'),
    ('linux/build-deb.sh', r'Version: [\d.]+', f'Version: {version}'),
    ('linux/build-deb.sh', r'nexus-agente_[\d.]+_all', f'nexus-agente_{version}_all'),
]
for name, pattern, replacement in rules:
    path = root / name
    old = path.read_text(encoding='utf-8')
    new, count = re.subn(pattern, replacement, old, count=1)
    if count != 1:
        raise SystemExit(f'Declaração de versão ausente: {name}')
    if old != new:
        if args.check:
            raise SystemExit(f'Versão divergente: {name}; execute scripts/sync-version.py')
        path.write_text(new, encoding='utf-8', newline='\n')
print(version)
