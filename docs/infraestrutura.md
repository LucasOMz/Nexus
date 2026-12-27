# Infraestrutura

Inventário de rede, servidores, energia e câmeras. O cadastro é feito na mão. A
descoberta automática é um extra e **nasce desligada**.

## Quem enxerga

Só administradores. Para liberar a mais alguém: **Administração → Usuários →
pessoa → Inventários que enxerga → Infraestrutura**.

## Por onde começar

1. Cadastrar o **rack** (altura em U).
2. Cadastrar o **nobreak** e o **switch principal**, já na posição do rack.
3. Na ficha do switch, aba **Portas**, dizer o que está ligado em cada porta.
4. O **desenho do rack** e o **mapa da rede** se montam sozinhos.

Equipamentos de rede que já estavam em Computadores vêm pelo botão **Trazer de
Computadores**, na lista. Também dá para importar por planilha.

## O que ele avisa

Baterias de nobreak, licença de firewall e contrato de suporte que vencem em até
60 dias, ou já venceram.

## Descoberta automática (opcional)

**Resumo → Descoberta automática.** Só o administrador liga, por planta.

- Precisa do SNMP v2c ligado no switch, **só para leitura**, e da porta UDP 161
  liberada do servidor do Nexus até os switches.
- Informar o IP do switch principal e a senha de leitura (comunidade SNMP). A
  senha fica criptografada e não aparece em relatórios nem no assistente.
- O Nexus lê o switch, segue os vizinhos (LLDP e CDP) e preenche as portas. O que
  a equipe preencheu na mão tem prioridade.
- O que não está cadastrado aparece em **Achados na rede**. Só entra no
  inventário depois de aprovado.
- Desligada, nada é lido. O que já foi cadastrado continua.

Limites: só endereços internos e até 200 equipamentos por leitura. O Nexus nunca
altera a configuração dos equipamentos.
