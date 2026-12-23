# Versão única dos agentes

`VERSION` é a fonte da versão pública de Windows e Linux. O site possui seu
próprio ciclo de versão. As fontes dos dois agentes ficam neste diretório no
repositório Nexus; a pasta irmã fora do Git é apenas uma cópia de trabalho.

Para lançar uma versão:

1. Atualize `Agente-Nexus/VERSION`, por exemplo para `1.0.1`.
2. Execute `python Agente-Nexus/scripts/sync-version.py`.
3. Faça commit e push das alterações dos dois agentes.
4. Crie e envie a tag `agente-v1.0.1` apontando para esse commit.

O workflow **Agentes Windows e Linux** compila o instalador oficial
(`NexusAgente-Setup-<versão>.exe`, com o MSI dentro), o DEB e o instalador de
teste (`installer_nexus.exe`), testa instalação, atualização e remoção e publica
todos com `SHA256SUMS.txt` na mesma release. O MSI não vai para a release. A descrição da release vem de
`NOTAS-DA-VERSAO.md`: atualize esse arquivo junto com `VERSION`.
Se qualquer plataforma falhar, nenhuma publicação é feita. A execução manual
em Actions também publica/atualiza a release `v<VERSION>`, útil para a v1.0.0.
Tags `v<VERSION>` do sistema também disparam a compilação se tiverem a mesma
versão dos agentes. Para ciclos independentes, use tags `agente-v<VERSION>`.

O pacote Windows 1.0.0 inclui migração pontual das versões antigas até 1.0.10
sem apagar a pasta de dados. Como os números foram reiniciados, remova pacotes
antigos dos pontos de distribuição para que não sejam reinstalados como uma
atualização sobre o novo 1.0.0. Versões futuras seguem ordem crescente normal.

Assinatura Authenticode não é adicionada automaticamente: exige certificado
corporativo e integração com a infraestrutura de assinatura da empresa.
