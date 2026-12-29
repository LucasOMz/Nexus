# Lançar uma versão do agente

Windows e Linux usam o mesmo número, que fica em `VERSION`. O agente sai na mesma
release do Nexus, com a versão 1.0.0 nos dois. A compilação e a publicação são **manuais**: o repositório não tem
automação para isso.

1. Atualize `Agente-Nexus/VERSION`, por exemplo para `1.0.1`.
2. Copie o número para os outros arquivos:

   ```bash
   python Agente-Nexus/scripts/sync-version.py
   ```

3. Atualize `NOTAS-DA-VERSAO.md`, os links do [README](../README.md#agente) e do
   [guia do agente](../docs/agente.md), e envie as alterações.
4. No Windows, dentro de `Agente-Nexus`, gere o MSI e depois o instalador, que fica
   em `dist\NexusAgente-Setup-<versão>.exe`:

   ```powershell
   .\build-msi.ps1
   ```

   ```powershell
   .\build-setup.ps1
   ```

5. No Linux, gere o pacote `.deb`:

   ```bash
   sh Agente-Nexus/linux/build-deb.sh
   ```

6. Teste a instalação, a atualização e a remoção em uma máquina de cada sistema.
7. No GitHub, anexe à release do Nexus (tag `v<versão>`) o `.exe`, o `.deb` e um
   `SHA256SUMS.txt` com os hashes dos dois. Se o agente não mudou, anexe os
   arquivos da release anterior.

O MSI não vai para a release: ele já está dentro do `.exe`. Para assinar os
arquivos, veja [Antivírus e assinatura](docs/antivirus-e-assinatura.md).
