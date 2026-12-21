"""Comandos de emergência, rodados no servidor.

Para quando ninguém consegue entrar pela tela: o único administrador perdeu
o celular do MFA, esqueceu a senha, ou as duas coisas.

    docker compose exec api python -m app.cli redefinir-mfa    admin@empresa.com
    docker compose exec api python -m app.cli redefinir-senha  admin@empresa.com
    docker compose exec api python -m app.cli redefinir-acesso admin@empresa.com

## Por que isto não abre uma brecha

Só roda quem tem acesso ao servidor, e quem tem esse acesso já pode mexer no
banco direto. O comando só troca o SQL na mão por algo conferido: pede para
redigitar o e-mail, derruba as sessões abertas e grava na auditoria.

## A senha temporária

Aparece **uma vez**, na saída do comando, e não vai para log nem auditoria.
No próximo login o sistema obriga a trocá-la (e a cadastrar o MFA de novo,
quando ele foi redefinido).

Conta do AD não tem senha aqui: a senha dela é a da rede, trocada no AD.
"""
from __future__ import annotations

import argparse
import secrets
import sys
from collections.abc import Callable

from sqlalchemy import func

from app.core.primeiro_acesso import limpar_mfa
from app.core.security import hash_password
from app.database import SessionLocal
from app.models.core import Usuario
from app.services import sessoes
from app.services.audit_service import audit

# Sem 0/O, 1/l/I: a senha é lida na tela e digitada à mão.
_LETRAS = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ"
_DIGITOS = "23456789"


def gerar_senha_temporaria() -> str:
    """Três blocos de quatro, com letras e números garantidos: `Kp7m-Xq3r-T9wz`."""
    while True:
        blocos = ["".join(secrets.choice(_LETRAS + _DIGITOS) for _ in range(4)) for _ in range(3)]
        senha = "-".join(blocos)
        if any(c in _DIGITOS for c in senha) and any(c in _LETRAS for c in senha):
            return senha


class ErroComando(Exception):
    pass


def _buscar(db, email: str) -> Usuario:
    usuario = db.query(Usuario).filter(
        func.lower(Usuario.email) == email.strip().lower(), Usuario.deleted_at.is_(None),
    ).with_for_update(of=Usuario).first()
    if usuario is None:
        raise ErroComando(f"Nenhum usuário com o e-mail {email}.")
    return usuario


def _confirmar(usuario: Usuario, acao: str, *, sim: bool, entrada: Callable[[str], str]) -> None:
    print(f"\n  Usuário:  {usuario.nome} <{usuario.email}>")
    print(f"  Papel:    {getattr(usuario.papel, 'value', usuario.papel)}  ·  conta {'do AD' if usuario.origem == 'ad' else 'local'}")
    print(f"  MFA:      {'ativo' if usuario.mfa_ativo else 'não cadastrado'}")
    if not usuario.ativo:
        print("  Situação: DESATIVADO (use --reativar para liberar o login)")
    print(f"\n  Vai {acao}.\n")
    if sim:
        return
    if not sys.stdin.isatty() and entrada is input:
        raise ErroComando("Sem terminal para confirmar. Rode com -it ou passe --sim.")
    if entrada("  Para confirmar, digite o e-mail do usuário: ").strip().lower() != usuario.email.strip().lower():
        raise ErroComando("E-mail diferente. Nada foi alterado.")


def redefinir(email: str, *, mfa: bool, senha: bool, reativar: bool = False, sim: bool = False,
              entrada: Callable[[str], str] = input) -> str | None:
    """Redefine MFA e/ou senha. Devolve a senha temporária, quando gerada."""
    db = SessionLocal()
    try:
        usuario = _buscar(db, email)
        if senha and usuario.origem != "local":
            raise ErroComando("Conta do AD: a senha é a da rede. Troque-a no AD; aqui dá para redefinir só o MFA.")
        partes = [p for p, ok in (("apagar o MFA (cadastra de novo no próximo login)", mfa),
                                   ("gerar uma senha temporária", senha),
                                   ("reativar a conta", reativar and not usuario.ativo)) if ok]
        _confirmar(usuario, ", ".join(partes) + " e derrubar as sessões abertas", sim=sim, entrada=entrada)

        nova = None
        diff: dict = {"origem": "comando no servidor"}
        if mfa:
            diff["mfa_estava_ativo"] = usuario.mfa_ativo
            limpar_mfa(usuario)
            usuario.mfa_recadastro_pendente = True
        if senha:
            nova = gerar_senha_temporaria()
            usuario.senha_hash = hash_password(nova)
            usuario.senha_temporaria = True
            diff["senha_temporaria"] = True
        if reativar and not usuario.ativo:
            usuario.ativo = True
            diff["reativado"] = True
        sessoes.revogar_do_usuario(db, usuario)
        acao = "redefinir_acesso_servidor" if mfa and senha else (
            "redefinir_mfa_servidor" if mfa else "redefinir_senha_servidor")
        audit(db, None, acao, "usuario", usuario.id, diff=diff)
        db.commit()
        return nova
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="Comandos de emergência do Nexus.")
    sub = parser.add_subparsers(dest="comando", required=True)
    ajuda = {
        "redefinir-mfa": "apaga o MFA; a pessoa cadastra de novo no próximo login",
        "redefinir-senha": "gera uma senha temporária (só conta local)",
        "redefinir-acesso": "as duas coisas: senha temporária e MFA",
    }
    for nome, texto in ajuda.items():
        p = sub.add_parser(nome, help=texto, description=texto)
        p.add_argument("email")
        p.add_argument("--sim", action="store_true", help="não pede confirmação (para script)")
        p.add_argument("--reativar", action="store_true", help="reativa a conta, se estiver desativada")
    args = parser.parse_args(argv)

    mfa = args.comando in ("redefinir-mfa", "redefinir-acesso")
    senha = args.comando in ("redefinir-senha", "redefinir-acesso")
    try:
        nova = redefinir(args.email, mfa=mfa, senha=senha, reativar=args.reativar, sim=args.sim)
    except ErroComando as exc:
        print(f"\n  ✗ {exc}\n", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\n  Cancelado. Nada foi alterado.\n", file=sys.stderr)
        return 1

    print("  ✓ Pronto. Sessões abertas foram encerradas e a ação ficou na auditoria.")
    if nova:
        print(f"\n  Senha temporária:  {nova}\n")
        print("  Ela aparece só agora. No próximo login o sistema pede uma senha nova.")
    if mfa:
        print("  No próximo login o sistema pede para cadastrar o MFA de novo.")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
