## Agente Nexus 1.1.0

### Downloads

| Arquivo | Para quê |
|---|---|
| `NexusAgente-1.1.0.msi` | **Windows, uso no parque.** Instala o serviço do Windows; aceita instalação silenciosa por GPO, Intune ou `msiexec /qn`. |
| `installer_nexus.exe` | **Windows, só para teste.** Instala para o usuário atual, sem administrador e sem serviço. |
| `nexus-agente_1.1.0_all.deb` | **Linux** Debian/Ubuntu. |
| `SHA256SUMS.txt` | Hashes para conferir os downloads. |

### Instalação silenciosa

```powershell
# MSI (terminal administrativo)
msiexec.exe /i "NexusAgente-1.1.0.msi" /qn /norestart SERVER="http://SEU-NEXUS" CODIGO="SEU-CODIGO-DE-INSTALACAO"

# Instalador de teste (PowerShell, na pasta do arquivo)
.\installer_nexus.exe --quiet --servidor http://SEU-NEXUS --codigo SEU-CODIGO-DE-INSTALACAO
```

O código de instalação é gerado em **Administração → Sistema → Agente Nexus**.
Para atualizar um MSI já vinculado, rode o mesmo comando sem `SERVER` e `CODIGO`.

### Novidades

- **Visual novo**: a janela do agente e o instalador de teste ganharam o visual de vidro na paleta do Nexus.
- **Uma janela só**: situação, coleta, conexão e diagnóstico na mesma tela. Configurar ou trocar o vínculo não abre mais outra janela nem pede elevação: o serviço recebe o pedido e confere a senha do agente no Nexus.
- **Intervalo de coleta definido no Nexus**: em **Administração → Agente Nexus**, escolha de 15 minutos a 24 horas. O agente (Windows e Linux) segue o valor a cada ciclo.
- **Instalador de teste sem serviço** (`installer_nexus.exe`), com instalação silenciosa por linha de comando.
- **Menos alertas de antivírus**: metadados completos no executável, sem extração de executáveis temporários e suporte a assinatura Authenticode (`scripts/assinar.ps1`).
- **Menos memória**: com a janela fechada, a bandeja libera a memória da interface.

### Requisitos

- Windows 10 ou 11 com .NET Framework 4.x (já vem no Windows).
- Nexus atualizado com o campo de intervalo de coleta (versão do sistema desta mesma data ou mais nova).
- Os executáveis ainda não são assinados: veja `Agente-Nexus/docs/antivirus-e-assinatura.md`.
