using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Reflection;
using System.Security.Principal;
using System.ServiceProcess;

namespace AgenteNexus
{
    /// <summary>
    /// A única ação da bandeja que exige administrador: iniciar o serviço
    /// parado. Usa o UAC padrão do Windows (verbo "runas") sobre o próprio
    /// executável assinado — sem manipular token, sem serviço auxiliar.
    ///
    /// Configurar a conexão NÃO passa mais por aqui: vai ao serviço pelo
    /// `CanalLocal`, sem processo elevado e sem segunda janela.
    /// </summary>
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
                case "iniciar-servico":
                    using (var servico = new ServiceController("NexusAgente"))
                    {
                        if (servico.Status == ServiceControllerStatus.Stopped) servico.Start();
                        servico.WaitForStatus(ServiceControllerStatus.Running, TimeSpan.FromSeconds(15));
                    }
                    return 0;
                default:
                    return 2;
            }
        }
    }
}
