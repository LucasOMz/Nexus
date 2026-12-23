"""Identidade do dispositivo (agente 1.2).

A chave ECDSA P-256 é a identidade da máquina no Nexus. Ela fica em
/var/lib/nexus-agente/chave.pem, dono root, modo 0600 (a pasta é 0700):
um usuário comum não lê nem apaga. O Nexus guarda só a chave pública; a cada
hora o serviço assina um desafio e recebe uma credencial de 1 hora.

Clone de imagem: junto da chave ficam o /etc/machine-id e o UUID da placa.
Se a configuração aparecer numa máquina com outras marcas, a identidade é
descartada e a máquina se inscreve de novo (volta para a fila do Nexus).
"""
import base64
import os
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from .core import read

KEY_FILE = 'chave.pem'


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


def load_key(root):
    try:
        raw = (Path(root) / KEY_FILE).read_bytes()
    except FileNotFoundError:
        return None
    return serialization.load_pem_private_key(raw, password=None)


def create_key(root):
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    path = Path(root) / KEY_FILE
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(pem)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)
    return key


def delete_key(root):
    (Path(root) / KEY_FILE).unlink(missing_ok=True)


def public_text(key):
    numbers = key.public_key().public_numbers()
    return 'P256:' + b64url(numbers.x.to_bytes(32, 'big')) + '.' + b64url(numbers.y.to_bytes(32, 'big'))


def sign(key, text):
    # DER; o Nexus aceita DER e r||s.
    return b64url(key.sign(text.encode(), ec.ECDSA(hashes.SHA256())))


def fingerprint():
    return {'machine_id': read('/etc/machine-id') or None,
            'uuid': read('/sys/class/dmi/id/product_uuid') or None}


def _valid_uuid(value):
    clean = (value or '').replace('-', '').upper()
    return len(clean) >= 16 and clean.strip('0') != '' and clean.strip('F') != ''


def differs(saved, current):
    """A configuração foi gravada em outra máquina (imagem, clone)?"""
    if not saved:
        return False
    if saved.get('machine_id') and current.get('machine_id') and saved['machine_id'] != current['machine_id']:
        return True
    if _valid_uuid(saved.get('uuid')) and _valid_uuid(current.get('uuid')) \
            and saved['uuid'].lower() != current['uuid'].lower():
        return True
    return False
