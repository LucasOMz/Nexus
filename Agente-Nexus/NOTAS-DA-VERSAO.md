## Agente Nexus 1.0.0

### Downloads

| Arquivo | Para quê |
|---|---|
| `NexusAgente-Setup-1.0.0.exe` | Windows. Dois cliques abrem a tela de instalação; `--quiet` instala em silêncio (GPO, SCCM, Intune). |
| `nexus-agente_1.0.0_all.deb` | Linux Debian/Ubuntu. |
| `SHA256SUMS.txt` | Hashes para conferir os downloads. |

### Instalação silenciosa

```powershell
# Instalar (terminal administrativo). --codigo é opcional
.\NexusAgente-Setup-1.0.0.exe --quiet --servidor http://SEU-NEXUS

# Atualizar um agente já vinculado, inclusive das versões de teste 1.1 e 1.2
.\NexusAgente-Setup-1.0.0.exe --quiet

# Remover
.\NexusAgente-Setup-1.0.0.exe --uninstall --quiet
```

```bash
# Linux
sudo apt install ./nexus-agente_1.0.0_all.deb
# Vindo das versões de teste 1.1 ou 1.2
sudo apt install --allow-downgrades ./nexus-agente_1.0.0_all.deb
sudo apt remove nexus-agente
```

### Novidades

- **Chave própria por máquina, sem token que expira:** cada agente cria um par de chaves na instalação (no TPM quando existe; sem TPM, protegida pelo Windows). O Nexus guarda só a chave pública e cada sessão é aberta por desafio assinado. Acaba o "token expirado" depois de um tempo funcionando.
- **Fila de aprovação:** sem código de instalação, a máquina entra na fila em Administração → Agente Nexus, com IP, MAC, modelo, serial e um código de conferência mostrado na janela do agente. Máquinas do domínio permitido podem ser aprovadas sozinhas, conforme a política.
- **Começa a reportar sozinho:** assim que a TI aprova, o agente percebe e envia o inventário, sem precisar abrir nada na máquina.
- **Imagens WDS/sysprep:** uma imagem com o agente instalado funciona em outros computadores. Cada cópia detecta que está em outro hardware, gera a própria chave e se inscreve; se o computador já está no Nexus, volta para o mesmo ativo.
- **Tela de aguardando aprovação** no visual de vidro do agente (Windows e Linux), com o código de conferência e as etapas.
- **Migração automática da versão de teste 1.1:** ao atualizar, a máquina com token fixo passa para a chave do dispositivo sem passar pela fila.

### Requisitos

- Windows 10 ou 11 com .NET Framework 4.x (já vem no Windows). TPM é opcional.
- Linux: Debian/Ubuntu com `python3-cryptography` (instalado pelo `apt`).
- Nexus atualizado com a aprovação de dispositivos (versão do sistema desta mesma data ou mais nova).
- O instalador ainda não é assinado digitalmente: o Windows SmartScreen pode pedir confirmação na primeira execução.

