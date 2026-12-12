using System;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using Microsoft.Win32;

internal static class Product {
    public const string Name = "TallyBeam";
    public const string Version = "2.3.0";
    public const string Launcher = "TallyBeam.exe";
    // Identifiers below predate the TallyBeam name. They stay unchanged so existing
    // installations upgrade in place and links in exported Excel reports keep working.
    public const string Marker = "MASK-OFF-DESIGN-INSTALL-1";
    public const string RegistryKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\OmerMetraj";
    public const string ProtocolKey = @"Software\Classes\maskmetraj";
    public static readonly string[] OldNames = {"MASK OF DESIGN METRAJ", "MASK OFF DESIGN", "Omer Metraj"};
    public static readonly string[] OldLaunchers = {"MaskOffDesign.exe", "MaskOfDesignMetraj.exe", "OmerMetraj.exe"};
    public static string[] ShortcutNames() { var names = new System.Collections.Generic.List<string>(OldNames); names.Insert(0, Name); return names.ToArray(); }
    public static string[] Launchers() { var names = new System.Collections.Generic.List<string>(OldLaunchers); names.Insert(0, Launcher); return names.ToArray(); }
    private static string LocalData { get { return Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData); } }
    // An installation made before the rename is upgraded where it is.
    public static string DefaultRoot { get {
        string old = Path.Combine(LocalData, "Programs", "OmerMetraj");
        return File.Exists(Path.Combine(old, "install-marker.txt")) || File.Exists(Path.Combine(old, "app", "app.py")) ? old : Path.Combine(LocalData, "Programs", "TallyBeam");
    } }
    // Keep in step with desktop/paths.py.
    public static string DataRoot { get {
        string chosen = Environment.GetEnvironmentVariable("TALLYBEAM_DATA_DIR");
        if (!String.IsNullOrEmpty(chosen)) return chosen;
        string old = Path.Combine(LocalData, "OmerMetrajData");
        return Directory.Exists(old) ? old : Path.Combine(LocalData, "TallyBeam");
    } }
    public static string Canonical(string path) { return Path.GetFullPath(path).TrimEnd(Path.DirectorySeparatorChar); }
    public static bool Same(string left, string right) { return String.Equals(Canonical(left), Canonical(right), StringComparison.OrdinalIgnoreCase); }
    public static string Child(string root, string relative) {
        if (String.IsNullOrWhiteSpace(relative) || Path.IsPathRooted(relative)) throw new IOException("Geçersiz paket yolu.");
        string result = Path.GetFullPath(Path.Combine(root, relative.Replace('/', Path.DirectorySeparatorChar)));
        if (!result.StartsWith(Canonical(root) + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)) throw new IOException("Paket yolu kurulum klasörünün dışında.");
        return result;
    }
    public static void CheckNoLinks(string path) {
        DirectoryInfo dir = new DirectoryInfo(Path.GetFullPath(path));
        while (dir != null) {
            if (dir.Exists && (dir.Attributes & FileAttributes.ReparsePoint) != 0) throw new IOException("Kurulum yolu bağlantı içermemeli: " + dir.FullName);
            dir = dir.Parent;
        }
    }
    public static string Quote(string value) { return "\"" + value.Replace("\"", "\\\"") + "\""; }
    public static object Shell() { return Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell")); }
    public static object Link(object shell, string path) { return shell.GetType().InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] {path}); }
    public static string Target(object link) { return Convert.ToString(link.GetType().InvokeMember("TargetPath", BindingFlags.GetProperty, null, link, null)); }
    public static void Set(object obj, string name, object value) { obj.GetType().InvokeMember(name, BindingFlags.SetProperty, null, obj, new object[] {value}); }
    public static string[] ShortcutFolders() { return new string[] {Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), Environment.GetFolderPath(Environment.SpecialFolder.Programs)}; }
    public static bool OwnedShortcut(object shell, string path, string root) {
        if (!File.Exists(path)) return false;
        object link = Link(shell, path);
        try {
            string target = Target(link);
            if (String.IsNullOrWhiteSpace(target)) return false;
            foreach (string exe in Launchers()) if (Same(target, Path.Combine(root, exe))) return true;
            return false;
        } finally { Marshal.FinalReleaseComObject(link); }
    }
    public static void RemoveOwnedShortcuts(string root) {
        object shell = Shell();
        try {
            foreach (string folder in ShortcutFolders()) foreach (string name in ShortcutNames()) {
                string path = Path.Combine(folder, name + ".lnk");
                if (OwnedShortcut(shell, path, root)) File.Delete(path);
            }
        } finally { Marshal.FinalReleaseComObject(shell); }
    }
    public static void RemoveRegistration(string root) {
        using (RegistryKey key = Registry.CurrentUser.OpenSubKey(RegistryKey)) {
            if (key == null || !Same(Convert.ToString(key.GetValue("InstallLocation", "")), root)) return;
        }
        Registry.CurrentUser.DeleteSubKeyTree(RegistryKey, false);
        using (RegistryKey command = Registry.CurrentUser.OpenSubKey(ProtocolKey + @"\shell\open\command")) {
            string expected = Quote(Path.Combine(root, Launcher)) + " --trace \"%1\"";
            if (command == null || !String.Equals(Convert.ToString(command.GetValue("", "")), expected, StringComparison.OrdinalIgnoreCase)) return;
        }
        Registry.CurrentUser.DeleteSubKeyTree(ProtocolKey, false);
    }
}
