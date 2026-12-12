using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Windows.Forms;
using System.Reflection;

[assembly: AssemblyTitle("TallyBeam")]
[assembly: AssemblyProduct("TallyBeam")]
[assembly: AssemblyVersion("2.3.0.0")]
internal static class Launcher {
    [STAThread]
    private static int Main(string[] args) {
        Application.EnableVisualStyles();
        string root = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
        string data = Product.DataRoot;
        try {
            Directory.CreateDirectory(data);
            // Excel links may start a second application while one is open.
            // Separate files prevent the first process from locking out the second.
            string log = Path.Combine(data, "launcher-" + Process.GetCurrentProcess().Id + ".log");
            if (File.Exists(log) && new FileInfo(log).Length > 2 * 1024 * 1024) File.Move(log, log + "." + DateTime.Now.ToString("yyyyMMddHHmmss"));
            using (StreamWriter output = new StreamWriter(log, true, new UTF8Encoding(false))) {
                output.AutoFlush = true;
                output.WriteLine("\n" + DateTime.Now.ToString("s") + " TallyBeam 2.3.0");
                ProcessStartInfo start = new ProcessStartInfo(Path.Combine(root, "runtime", "python.exe"), "-u " + Product.Quote(Path.Combine(root, "app", "launch.py")));
                foreach (string arg in args) start.Arguments += " " + Product.Quote(arg);
                start.WorkingDirectory = Path.Combine(root, "app");
                start.UseShellExecute = false; start.CreateNoWindow = true;
                start.RedirectStandardOutput = true; start.RedirectStandardError = true;
                start.StandardOutputEncoding = Encoding.UTF8; start.StandardErrorEncoding = Encoding.UTF8;
                start.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
                using (Process child = new Process()) {
                    child.StartInfo = start;
                    object writeLock = new object();
                    child.OutputDataReceived += delegate(object s, DataReceivedEventArgs e) { if (e.Data != null) lock (writeLock) output.WriteLine(e.Data); };
                    child.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e) { if (e.Data != null) lock (writeLock) output.WriteLine(e.Data); };
                    child.Start(); child.BeginOutputReadLine(); child.BeginErrorReadLine(); child.WaitForExit();
                    if (child.ExitCode != 0) {
                        MessageBox.Show("Uygulama beklenmedik şekilde kapandı. Projeleriniz veri klasöründe korunur.\n\nAyrıntılar: " + log, Product.Name, MessageBoxButtons.OK, MessageBoxIcon.Error);
                    }
                    return child.ExitCode;
                }
            }
        } catch (Exception ex) {
            MessageBox.Show("Uygulama başlatılamadı. Kurulum dosyasını yeniden çalıştırabilirsiniz.\n\n" + ex.Message, Product.Name, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
