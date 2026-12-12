using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("TallyBeam Kaldır")]
[assembly: AssemblyProduct("TallyBeam")]
[assembly: AssemblyVersion("2.3.0.0")]
internal static class Uninstaller {
    [STAThread]
    private static int Main(string[] args) {
        Application.EnableVisualStyles();
        bool quiet = args.Contains("--quiet");
        try {
            string self = Assembly.GetExecutingAssembly().Location;
            bool removing = args.Length >= 3 && args[0] == "--remove";
            string root = Product.Canonical(removing ? args[1] : Path.GetDirectoryName(self));
            Product.CheckNoLinks(root);
            string marker = Product.Child(root, "install-marker.txt");
            if (!File.Exists(marker) || File.ReadAllText(marker).Trim() != Product.Marker) throw new IOException("Kurulum klasörü doğrulanamadı.");
            if (!removing) {
                if (!quiet && MessageBox.Show("TallyBeam kaldırılsın mı?\n\nProjeler, fiyat kütüphanesi ve önceki sürüm yedekleri korunur. Program açıksa önce kapatın.", Product.Name, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return 0;
                string copy = Path.Combine(Path.GetTempPath(), "TallyBeam-uninstall-" + Guid.NewGuid().ToString("N") + ".exe");
                File.Copy(self, copy);
                Process.Start(new ProcessStartInfo(copy, "--remove " + Product.Quote(root) + " " + Process.GetCurrentProcess().Id + (quiet ? " --quiet" : "")) {UseShellExecute = false, CreateNoWindow = true});
                return 0;
            }
            int parent;
            if (Int32.TryParse(args[2], out parent)) try { using (var process = Process.GetProcessById(parent)) process.WaitForExit(5000); } catch (ArgumentException) {}
            string manifest = Product.Child(root, "installed-files.txt");
            string[] files = File.ReadAllLines(manifest);
            // Validate all entries before touching anything. Only distributed paths can be removed.
            foreach (string relative in files) {
                string unix = relative.Replace('\\', '/');
                if (!(unix.StartsWith("app/", StringComparison.Ordinal) || unix.StartsWith("runtime/", StringComparison.Ordinal) || unix == Product.Launcher || unix == "Uninstall.exe" || unix == "install-marker.txt" || unix == "installed-files.txt")) throw new IOException("Geçersiz kurulum dosya listesi.");
                Product.CheckNoLinks(Path.GetDirectoryName(Product.Child(root, relative)));
            }
            // A running interpreter keeps its executable locked. Check before removing files.
            string python = Product.Child(root, "runtime/python.exe");
            if (File.Exists(python)) using (File.Open(python, FileMode.Open, FileAccess.ReadWrite, FileShare.None)) {}
            foreach (string relative in files.Where(x => x != "installed-files.txt" && x != "install-marker.txt")) {
                string path = Product.Child(root, relative); if (File.Exists(path)) File.Delete(path);
            }
            // Remove only empty directories; user-created files and rollback backups remain.
            var directories = new System.Collections.Generic.HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (string relative in files) {
                string dir = Path.GetDirectoryName(Product.Child(root, relative));
                while (!Product.Same(dir, root)) { directories.Add(dir); dir = Path.GetDirectoryName(dir); }
            }
            foreach (string dir in directories.OrderByDescending(x => x.Length)) {
                Product.CheckNoLinks(dir);
                if (Directory.Exists(dir) && Directory.GetFileSystemEntries(dir).Length == 0) Directory.Delete(dir);
            }
            if (Product.Same(root, Product.DefaultRoot)) { Product.RemoveOwnedShortcuts(root); Product.RemoveRegistration(root); }
            // Retain the ownership marker so reinstall can safely reuse the folder
            // when user files, generated caches or previous-version backups remain.
            File.Delete(manifest);
            if (!quiet) MessageBox.Show("TallyBeam kaldırıldı.\n\nProjeler, fiyat kütüphanesi ve önceki sürüm yedekleri korundu.", Product.Name, MessageBoxButtons.OK, MessageBoxIcon.Information);
            return 0;
        } catch (Exception ex) {
            if (!quiet) MessageBox.Show("Kaldırma tamamlanamadı. Açık programı kapatıp yeniden deneyin.\n\n" + ex.Message, Product.Name, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
