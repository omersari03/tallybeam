using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("TallyBeam Kurulum")]
[assembly: AssemblyProduct("TallyBeam")]
[assembly: AssemblyVersion("2.3.0.0")]
internal static class Setup {
    internal static string Root = Product.DefaultRoot;
    internal static bool Quiet, NoLaunch, TestInstall;
    internal static string LogPath;
    internal static Action<int, string> Progress = delegate {};
    [STAThread]
    private static int Main(string[] args) {
        Application.EnableVisualStyles();
        try {
            for (int i = 0; i < args.Length; i++) {
                if (args[i] == "--quiet") Quiet = true;
                else if (args[i] == "--no-launch") NoLaunch = true;
                else if (args[i] == "--no-shortcuts") TestInstall = true;
                else if (args[i] == "--target" && i + 1 < args.Length) { Root = args[++i]; TestInstall = true; }
                else throw new ArgumentException("Bilinmeyen kurulum seçeneği: " + args[i]);
            }
            Root = Product.Canonical(Root);
            if (TestInstall && Product.Same(Root, Product.DefaultRoot)) throw new ArgumentException("Deneme kurulumu farklı bir klasör kullanmalıdır.");
            if (TestInstall) NoLaunch = true;
            LogPath = Path.Combine(Path.GetTempPath(), "TallyBeam-install-" + DateTime.Now.ToString("yyyyMMdd-HHmmss") + ".log");
            using (var mutex = new System.Threading.Mutex(false, @"Local\TallyBeamSetup")) {
                if (!mutex.WaitOne(0)) throw new IOException("Başka bir TallyBeam kurulumu çalışıyor.");
                try {
                    if (Quiet) { Install(); return 0; }
                    Application.Run(new SetupForm());
                    return SetupForm.Result;
                } finally { mutex.ReleaseMutex(); }
            }
        } catch (Exception ex) {
            if (LogPath != null) Log("FAILED: " + ex);
            if (!Quiet) MessageBox.Show(ex.Message + "\n\nKurulum günlüğü: " + LogPath, Product.Name, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
    internal static void Log(string message) { File.AppendAllText(LogPath, DateTime.Now.ToString("s") + " " + message + Environment.NewLine, new UTF8Encoding(false)); }
    private static void Report(int value, string message) { Log(message); Progress(value, message); }
    private static void ValidateRoot() {
        Product.CheckNoLinks(Root);
        if (Root.Length < 10 || Product.Same(Root, Path.GetPathRoot(Root)) || Product.Same(Root, Environment.GetFolderPath(Environment.SpecialFolder.UserProfile))) throw new IOException("Geçersiz kurulum klasörü.");
        if (Directory.Exists(Root) && Directory.GetFileSystemEntries(Root).Length != 0) {
            bool ours = File.Exists(Path.Combine(Root, "install-marker.txt")) && File.ReadAllText(Path.Combine(Root, "install-marker.txt")).Trim() == Product.Marker;
            bool legacy = File.Exists(Path.Combine(Root, "app", "app.py")) && File.Exists(Path.Combine(Root, "runtime", "python.exe")) && File.Exists(Path.Combine(Root, "MaskOfDesignMetraj.exe"));
            if (!ours && !legacy) throw new IOException("Hedef klasörde bu programa ait olduğu doğrulanamayan dosyalar var. Kurulum durduruldu.");
        }
        foreach (string name in OwnedPaths) Product.CheckNoLinks(Path.Combine(Root, name));
        // Do not mix old in-memory modules with newly activated files.
        foreach (var process in Process.GetProcesses()) {
            using (process) {
                string executable = null;
                try { executable = process.MainModule.FileName; } catch (Win32Exception) {} catch (InvalidOperationException) {}
                if (String.IsNullOrEmpty(executable)) continue;
                var running = new List<string>(Product.Launchers()) {@"runtime\python.exe", @"runtime\pythonw.exe"};
                foreach (string relative in running) {
                    if (Product.Same(executable, Path.Combine(Root, relative))) throw new IOException("TallyBeam açık. Programı kapatıp kurulumu yeniden başlatın.");
                }
            }
        }
        var drive = new DriveInfo(Path.GetPathRoot(Root));
        if (drive.AvailableFreeSpace < 1600L * 1024 * 1024) throw new IOException("Kurulum için en az 1,6 GB boş disk alanı gereklidir.");
    }
    private static readonly string[] OwnedPaths = {"app", "runtime", Product.Launcher, "Uninstall.exe", "install-marker.txt", "installed-files.txt"};
    internal static void Install() {
        Report(1, "Kurulum hazırlanıyor…");
        ValidateRoot();
        Directory.CreateDirectory(Root);
        string stage = Path.Combine(Root, ".install-" + Guid.NewGuid().ToString("N"));
        string backup = Path.Combine(Root, "backups", DateTime.Now.ToString("yyyyMMdd-HHmmss") + "-" + Guid.NewGuid().ToString("N").Substring(0, 6));
        Directory.CreateDirectory(stage);
        var movedOld = new List<string>(); var movedNew = new List<string>();
        Integration integration = null;
        try {
            Extract(stage);
            Report(72, "Bileşenler ve ana pencere kontrol ediliyor…");
            CheckStartup(stage);
            Report(88, "Önceki sürüm yedekleniyor…");
            var previous = new List<string>(OwnedPaths); previous.AddRange(Product.OldLaunchers);
            foreach (string name in previous) {
                string source = Path.Combine(Root, name);
                if (Directory.Exists(source) || File.Exists(source)) {
                    Directory.CreateDirectory(backup);
                    Move(source, Path.Combine(backup, name)); movedOld.Add(name);
                }
            }
            foreach (string name in OwnedPaths) { Move(Path.Combine(stage, name), Path.Combine(Root, name)); movedNew.Add(name); }
            if (!TestInstall) { integration = new Integration(Root, backup); integration.Apply(); }
            File.Copy(Path.Combine(stage, "startup-check.log"), Path.Combine(Root, "startup-check.log"), true);
            Log("SUCCESS: " + Root + " | backup: " + (movedOld.Count == 0 ? "none" : backup));
            File.Copy(LogPath, Path.Combine(Root, "install.log"), true);
            Report(100, "TallyBeam 2.3.0 hazır.");
        } catch (Exception ex) {
            Log("ROLLBACK: " + ex);
            var rollbackErrors = new List<string>();
            if (integration != null) try { integration.Restore(); } catch (Exception problem) { rollbackErrors.Add(problem.Message); }
            movedNew.Reverse();
            foreach (string name in movedNew) try { Move(Path.Combine(Root, name), Path.Combine(stage, name)); } catch (Exception problem) { rollbackErrors.Add(name + ": " + problem.Message); }
            foreach (string name in movedOld) try { Move(Path.Combine(backup, name), Path.Combine(Root, name)); } catch (Exception problem) { rollbackErrors.Add(name + ": " + problem.Message); }
            if (rollbackErrors.Count > 0) {
                Log("ROLLBACK NEEDS ATTENTION: " + String.Join("; ", rollbackErrors));
                // Keep every staging file when rollback could not fully restore the previous state.
                stage = null;
                throw new IOException("Kurulum tamamlanamadı. Önceki dosyalar şu klasörde korunuyor: " + backup + "\n" + String.Join("; ", rollbackErrors), ex);
            }
            throw new IOException("Kurulum tamamlanamadı; önceki sürüm ve kullanıcı verileri korundu. Program açıksa kapatıp yeniden deneyin.\n\n" + ex.Message, ex);
        } finally {
            if (stage != null && Directory.Exists(stage)) {
                try { Product.CheckNoLinks(stage); Directory.Delete(stage, true); } catch (Exception ex) { Log("Temporary cleanup: " + ex.Message); }
            }
        }
    }
    private static void Move(string source, string dest) { if (Directory.Exists(source)) Directory.Move(source, dest); else File.Move(source, dest); }
    private static void Extract(string stage) {
        string payload = Path.Combine(stage, "payload.zip");
        using (FileStream exe = File.OpenRead(Assembly.GetExecutingAssembly().Location)) {
            if (exe.Length < 56) throw new IOException("Eksik kurulum paketi.");
            exe.Position = exe.Length - 56;
            var reader = new BinaryReader(exe);
            long offset = reader.ReadInt64(); byte[] digest = reader.ReadBytes(32);
            if (Encoding.ASCII.GetString(reader.ReadBytes(16)) != "TALLYBEAM_PAYLD1") throw new IOException("Kurulum paketi imzası bulunamadı.");
            long length = exe.Length - 56 - offset;
            if (offset < 1024 || length <= 0) throw new IOException("Geçersiz paket uzunluğu.");
            exe.Position = offset;
            using (FileStream output = File.Create(payload)) using (var hash = SHA256.Create()) {
                byte[] buffer = new byte[1024 * 1024]; long remaining = length;
                while (remaining > 0) { int n = exe.Read(buffer, 0, (int)Math.Min(buffer.Length, remaining)); if (n == 0) throw new EndOfStreamException(); output.Write(buffer, 0, n); hash.TransformBlock(buffer, 0, n, null, 0); remaining -= n; }
                hash.TransformFinalBlock(new byte[0], 0, 0);
                if (Convert.ToBase64String(hash.Hash) != Convert.ToBase64String(digest)) throw new IOException("Kurulum dosyası bozuk veya eksik. Yeni bir kopya kullanın.");
            }
        }
        Report(8, "Çevrimdışı bileşenler açılıyor…");
        using (var archive = ZipFile.OpenRead(payload)) {
            long total = 0, completed = 0; foreach (var entry in archive.Entries) total += entry.Length;
            int last = -1;
            foreach (var entry in archive.Entries) {
                string path = Product.Child(stage, entry.FullName);
                if (entry.FullName.EndsWith("/")) { Directory.CreateDirectory(path); continue; }
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                using (var input = entry.Open()) using (var output = File.Create(path)) input.CopyTo(output);
                completed += entry.Length;
                int value = 8 + (int)(completed * 61 / Math.Max(1, total));
                if (value != last) { Progress(value, "Çevrimdışı bileşenler açılıyor… %" + value); last = value; }
            }
        }
        File.Delete(payload);
        foreach (string name in OwnedPaths) if (!File.Exists(Path.Combine(stage, name)) && !Directory.Exists(Path.Combine(stage, name))) throw new IOException("Pakette gerekli dosya eksik: " + name);
    }
    private static void CheckStartup(string stage) {
        var start = new ProcessStartInfo(Path.Combine(stage, "runtime", "python.exe"), "-u " + Product.Quote(Path.Combine(stage, "app", "check_install.py")));
        start.WorkingDirectory = Path.Combine(stage, "app"); start.UseShellExecute = false; start.CreateNoWindow = true;
        start.RedirectStandardOutput = true; start.RedirectStandardError = true;
        start.StandardOutputEncoding = Encoding.UTF8; start.StandardErrorEncoding = Encoding.UTF8;
        start.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
        using (var process = new Process()) {
            process.StartInfo = start;
            process.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e) { if (e.Data != null) lock (typeof(Setup)) Log(e.Data); };
            process.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e) { if (e.Data != null) lock (typeof(Setup)) Log(e.Data); };
            process.Start(); process.BeginOutputReadLine(); process.BeginErrorReadLine();
            if (!process.WaitForExit(90000)) { process.Kill(); process.WaitForExit(); throw new IOException("Açılış kontrolü 90 saniye içinde tamamlanamadı."); }
            process.WaitForExit();
            if (process.ExitCode != 0) {
                string detail = Path.Combine(stage, "startup-check.log");
                if (File.Exists(detail)) Log(File.ReadAllText(detail));
                throw new IOException("Yeni sürümün açılış kontrolü başarısız. Ayrıntılar kurulum günlüğüne yazıldı.");
            }
        }
    }
    private sealed class Integration {
        private string root, backup;
        private Dictionary<string, byte[]> links = new Dictionary<string, byte[]>();
        private Dictionary<string, object> values = new Dictionary<string, object>();
        private Dictionary<string, RegistryValueKind> kinds = new Dictionary<string, RegistryValueKind>();
        private bool existed;
        private RegistrySnapshot protocol;
        private sealed class RegistrySnapshot {
            internal bool Exists;
            internal Dictionary<string, object> Values = new Dictionary<string, object>();
            internal Dictionary<string, RegistryValueKind> Kinds = new Dictionary<string, RegistryValueKind>();
            internal Dictionary<string, RegistrySnapshot> Children = new Dictionary<string, RegistrySnapshot>();
            internal RegistrySnapshot(RegistryKey key) {
                Exists = key != null;
                if (key == null) return;
                foreach (string name in key.GetValueNames()) { Values[name] = key.GetValue(name, null, RegistryValueOptions.DoNotExpandEnvironmentNames); Kinds[name] = key.GetValueKind(name); }
                foreach (string name in key.GetSubKeyNames()) using (RegistryKey child = key.OpenSubKey(name)) Children[name] = new RegistrySnapshot(child);
            }
            internal void Write(RegistryKey key) {
                foreach (var pair in Values) key.SetValue(pair.Key, pair.Value, Kinds[pair.Key]);
                foreach (var pair in Children) using (RegistryKey child = key.CreateSubKey(pair.Key)) pair.Value.Write(child);
            }
        }
        public Integration(string installRoot, string backupRoot) {
            root = installRoot; backup = backupRoot;
            using (RegistryKey key = Registry.CurrentUser.OpenSubKey(Product.ProtocolKey)) protocol = new RegistrySnapshot(key);
            foreach (string folder in Product.ShortcutFolders()) foreach (string name in Product.ShortcutNames()) {
                string path = Path.Combine(folder, name + ".lnk"); links[path] = File.Exists(path) ? File.ReadAllBytes(path) : null;
            }
            using (RegistryKey key = Registry.CurrentUser.OpenSubKey(Product.RegistryKey)) {
                existed = key != null;
                if (key != null) foreach (string name in key.GetValueNames()) { values[name] = key.GetValue(name); kinds[name] = key.GetValueKind(name); }
            }
        }
        public void Apply() {
            object shell = Product.Shell();
            try {
                foreach (string folder in Product.ShortcutFolders()) {
                    Directory.CreateDirectory(folder);
                    string path = Path.Combine(folder, Product.Name + ".lnk");
                    if (File.Exists(path) && !Product.OwnedShortcut(shell, path, root)) throw new IOException("Aynı isimde başka bir kısayol var: " + path);
                    object shortcut = Product.Link(shell, path);
                    try {
                        Product.Set(shortcut, "TargetPath", Path.Combine(root, Product.Launcher)); Product.Set(shortcut, "WorkingDirectory", Path.Combine(root, "app"));
                        Product.Set(shortcut, "IconLocation", Path.Combine(root, Product.Launcher) + ",0"); Product.Set(shortcut, "Description", "TallyBeam · Metraj ve maliyet");
                        shortcut.GetType().InvokeMember("Save", BindingFlags.InvokeMethod, null, shortcut, null);
                    } finally { Marshal.FinalReleaseComObject(shortcut); }
                    foreach (string name in Product.OldNames) {
                        string old = Path.Combine(folder, name + ".lnk"); if (!Product.Same(old,path) && Product.OwnedShortcut(shell, old, root)) File.Delete(old);
                    }
                }
            } finally { Marshal.FinalReleaseComObject(shell); }
            using (RegistryKey key = Registry.CurrentUser.CreateSubKey(Product.RegistryKey)) {
                key.SetValue("DisplayName", Product.Name); key.SetValue("DisplayVersion", Product.Version); key.SetValue("Publisher", Product.Name);
                key.SetValue("DisplayIcon", Path.Combine(root, Product.Launcher) + ",0"); key.SetValue("InstallLocation", root);
                key.SetValue("UninstallString", Product.Quote(Path.Combine(root, "Uninstall.exe")));
                key.SetValue("NoModify", 1, RegistryValueKind.DWord); key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
            }
            using (RegistryKey key = Registry.CurrentUser.CreateSubKey(Product.ProtocolKey)) {
                key.SetValue("", "URL:TallyBeam"); key.SetValue("URL Protocol", "");
                using (RegistryKey command = key.CreateSubKey(@"shell\open\command")) command.SetValue("", Product.Quote(Path.Combine(root, Product.Launcher)) + " --trace \"%1\"");
            }
        }
        public void Restore() {
            foreach (var pair in links) { if (pair.Value == null) { if (File.Exists(pair.Key)) File.Delete(pair.Key); } else File.WriteAllBytes(pair.Key, pair.Value); }
            Registry.CurrentUser.DeleteSubKeyTree(Product.RegistryKey, false);
            if (existed) using (RegistryKey key = Registry.CurrentUser.CreateSubKey(Product.RegistryKey)) foreach (var pair in values) key.SetValue(pair.Key, pair.Value, kinds[pair.Key]);
            Registry.CurrentUser.DeleteSubKeyTree(Product.ProtocolKey, false);
            if (protocol.Exists) using (RegistryKey key = Registry.CurrentUser.CreateSubKey(Product.ProtocolKey)) protocol.Write(key);
        }
    }
}

internal sealed class SetupForm : Form {
    internal static int Result = 1;
    private Label status; private ProgressBar progress; private Button install, finish; private CheckBox launch; private bool running;
    internal SetupForm() {
        Text = "TallyBeam · Kurulum"; ClientSize = new Size(620, 350); StartPosition = FormStartPosition.CenterScreen;
        Font = new Font("Segoe UI", 10); BackColor = Color.FromArgb(248, 246, 251); ForeColor = Color.FromArgb(48, 40, 65);
        FormBorderStyle = FormBorderStyle.FixedDialog; MaximizeBox = false;
        try { Icon = Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location); } catch {}
        var title = new Label {Text = "TallyBeam", Font = new Font("Segoe UI", 24, FontStyle.Bold), AutoSize = true, Location = new Point(30, 25)};
        var detail = new Label {Text = "Sürüm 2.3.0  ·  Çevrimdışı kurulum\n\nProjeleriniz ve fiyat kütüphaneniz korunur.\nÖnceki uygulama dosyaları yedeklenir. Açık programı kapatın.", AutoSize = false, Size = new Size(560, 95), Location = new Point(32, 84)};
        status = new Label {Text = "Kurulum konumu: " + Setup.Root, AutoSize = false, Size = new Size(560, 44), Location = new Point(32, 182)};
        progress = new ProgressBar {Minimum = 0, Maximum = 100, Size = new Size(554, 14), Location = new Point(32, 235)};
        install = new Button {Text = "Kurulumu başlat", Size = new Size(168, 42), Location = new Point(418, 278), BackColor = Color.FromArgb(222, 211, 243), FlatStyle = FlatStyle.Flat};
        finish = new Button {Text = "Kapat", Size = install.Size, Location = install.Location, Visible = false};
        launch = new CheckBox {Text = "Programı aç", AutoSize = true, Location = new Point(32, 288), Checked = !Setup.NoLaunch, Visible = false};
        Controls.AddRange(new Control[] {title, detail, status, progress, install, finish, launch});
        install.Click += delegate { BeginInstall(); };
        finish.Click += delegate { if (Result == 0 && launch.Checked) Process.Start(new ProcessStartInfo(Path.Combine(Setup.Root, Product.Launcher)) {WorkingDirectory = Setup.Root}); Close(); };
        FormClosing += delegate(object sender, FormClosingEventArgs e) { if (running) e.Cancel = true; };
    }
    private void BeginInstall() {
        running = true; install.Enabled = false;
        Setup.Progress = delegate(int value, string message) { if (!IsDisposed) BeginInvoke((Action)delegate { progress.Value = Math.Min(100, Math.Max(0, value)); status.Text = message; }); };
        var worker = new BackgroundWorker();
        worker.DoWork += delegate { Setup.Install(); };
        worker.RunWorkerCompleted += delegate(object sender, RunWorkerCompletedEventArgs e) {
            running = false; install.Visible = false; finish.Visible = true;
            if (e.Error == null) { Result = 0; progress.Value = 100; status.Text = "Kurulum tamamlandı. TallyBeam kullanıma hazır."; launch.Visible = !Setup.TestInstall; }
            else { Setup.Log("FAILED: " + e.Error); status.Text = "Kurulum tamamlanamadı. Önceki sürüm korundu."; MessageBox.Show(this, e.Error.Message + "\n\nGünlük: " + Setup.LogPath, Product.Name, MessageBoxButtons.OK, MessageBoxIcon.Error); }
        };
        worker.RunWorkerAsync();
    }
}
