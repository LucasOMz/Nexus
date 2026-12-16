using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Reflection;
using System.Security.Principal;
using System.ServiceProcess;
using System.Windows.Forms;

namespace AgenteNexus
{
    internal static class Privilegio
    {
        internal static int ExecutarElevado(string operacao)
        {
            using (var identidade = WindowsIdentity.GetCurrent())
            {
                if (new WindowsPrincipal(identidade).IsInRole(WindowsBuiltInRole.Administrator))
                    return ExecutarOperacao(operacao);
            }

            var inicio = new ProcessStartInfo
            {
                FileName = Assembly.GetExecutingAssembly().Location,
                Arguments = operacao,
                UseShellExecute = true,
                Verb = "runas",
            };
            try
            {
                using (var processo = Process.Start(inicio))
                {
                    processo.WaitForExit();
                    return processo.ExitCode;
                }
            }
            catch (Win32Exception ex)
            {
                if (ex.NativeErrorCode == 1223) return 3; // UAC cancelado
                throw;
            }
        }

        internal static int ExecutarOperacao(string operacao)
        {
            using (var identidade = WindowsIdentity.GetCurrent())
            {
                if (!new WindowsPrincipal(identidade).IsInRole(WindowsBuiltInRole.Administrator))
                    return 2;
            }

            switch (operacao)
            {
                case "configurar":
                    Application.EnableVisualStyles();
                    string erro;
                    var config = Configuracao.Carregar(out erro);
                    if (erro != null)
                    {
                        MessageBox.Show(erro, "Agente Nexus");
                        return 3;
                    }
                    if (config != null)
                    {
                        using (var pedido = new JanelaSenha("Autorizar alteração", "Continuar", Comandos.ValidarSenhaFechamento))
                            if (pedido.ShowDialog() != DialogResult.OK) return 3;
                    }
                    using (var janela = new JanelaConfiguracao())
                        return janela.ShowDialog() == DialogResult.OK ? 0 : 3;
                case "enviar-manual":
                    Comandos.TentarRegistroPendente();
                    return Comandos.Enviar();
                case "iniciar-servico":
                    using (var servico = new ServiceController("NexusAgente"))
                    {
                        if (servico.Status == ServiceControllerStatus.Stopped) servico.Start();
                        servico.WaitForStatus(ServiceControllerStatus.Running, TimeSpan.FromSeconds(15));
                    }
                    return 0;
                case "parar-servico":
                    using (var servico = new ServiceController("NexusAgente"))
                    {
                        if (servico.Status == ServiceControllerStatus.Running)
                        {
                            servico.Stop();
                            servico.WaitForStatus(ServiceControllerStatus.Stopped, TimeSpan.FromSeconds(20));
                        }
                    }
                    return 0;
                default:
                    return 2;
            }
        }
    }
}
