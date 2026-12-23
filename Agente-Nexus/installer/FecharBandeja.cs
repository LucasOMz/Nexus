using System;
using System.Diagnostics;
using System.IO;
using System.Management;
using System.Text.RegularExpressions;

// Runs from the MSI Binary table, independently of the file being replaced.
internal static class FecharBandeja
{
    internal static bool EhBandeja(string caminho, string comando, int sessao, string esperado)
    {
        if (sessao == 0 || !string.Equals(caminho, esperado, StringComparison.OrdinalIgnoreCase))
            return false;
        string exe = Regex.Escape(esperado);
        return Regex.IsMatch(comando ?? "", "^\\s*(?:\"" + exe + "\"|" + exe
            + ")(?:\\s+(?:--logon|bandeja|tray))?\\s*$", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    }

    private static int Main()
    {
        string esperado = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
            @"Nexus\Agente\agente.exe");
        using (var busca = new ManagementObjectSearcher(
            "SELECT ProcessId,SessionId,ExecutablePath,CommandLine,CreationDate FROM Win32_Process WHERE Name='agente.exe'"))
        using (var lista = busca.Get())
        foreach (ManagementObject item in lista)
        using (item)
        {
            if (!EhBandeja((string)item["ExecutablePath"], (string)item["CommandLine"],
                Convert.ToInt32(item["SessionId"]), esperado)) continue;
            try
            {
                using (var processo = Process.GetProcessById(Convert.ToInt32(item["ProcessId"])))
                {
                    // Pin the process and check its identity again in case Windows recycled its PID.
                    var handle = processo.Handle;
                    var inicio = ManagementDateTimeConverter.ToDateTime((string)item["CreationDate"]);
                    if (Math.Abs((processo.StartTime - inicio).TotalMilliseconds) >= 1 ||
                        !string.Equals(processo.MainModule.FileName, esperado, StringComparison.OrdinalIgnoreCase)) continue;
                    processo.Kill();
                    if (!processo.WaitForExit(5000)) return 1;
                }
            }
            catch (ArgumentException) { /* Already exited. */ }
            catch (InvalidOperationException) { /* Already exited. */ }
        }
        return 0;
    }
}
