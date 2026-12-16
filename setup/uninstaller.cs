// Uninstall.exe, installed next to the app and listed in Windows' Apps list.
//   Uninstall.exe [/quiet]
// Removes what the setup put there (installed-files.txt) and what the app made itself. The other programs
// it came with each have a checkbox, off at first because something else may use them. /quiet removes the app only.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

static class Uninstaller
{
    const string AppName = "GameCube Adapter as Xbox Controllers";
    const string Id = "GameCubeAdapterToXbox";

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern IntPtr FindWindow(string className, string windowName);

    [STAThread]
    static int Main(string[] args)
    {
        Application.EnableVisualStyles();
        bool quiet = Array.Exists(args, delegate(string a) { return a.ToLowerInvariant() == "/quiet"; });
        int from = Array.IndexOf(args, "/from");
        try
        {
            if (from < 0)
            {
                string here = Path.GetDirectoryName(Application.ExecutablePath);
                if (!File.Exists(Path.Combine(here, "installed-files.txt")))
                {
                    if (!quiet) MessageBox.Show("The list of installed files is missing from\n" + here + "\n\nNothing was removed.", AppName);
                    return 1;
                }
                string also = "";
                if (!quiet)
                    using (var ask = new Choice(here))
                    {
                        if (ask.ShowDialog() != DialogResult.OK) return 2;
                        also = ask.Picked();
                    }
                if (FindWindow("GameCubeXboxTrayWindow", null) != IntPtr.Zero)
                {
                    if (!quiet) MessageBox.Show("The app is open. Close it first (look for its icon by the clock), then uninstall again.", AppName);
                    return 3;
                }
                // A running program can't delete itself: a copy in the temporary folder does the work.
                string copy = Path.Combine(Path.GetTempPath(), Id + "-Uninstall.exe");
                File.Copy(Application.ExecutablePath, copy, true);
                Process.Start(new ProcessStartInfo(copy, "/from \"" + here + "\" " + Process.GetCurrentProcess().Id + (also != "" ? " /also " + also : "") + (quiet ? " /quiet" : ""))
                    { UseShellExecute = false, WorkingDirectory = Path.GetTempPath() });
                return 0;
            }
            try { Process.GetProcessById(int.Parse(args[from + 2])).WaitForExit(10000); }
            catch (ArgumentException) { }                       // it has already ended
            string home = Path.GetFullPath(args[from + 1]);
            int at = Array.IndexOf(args, "/also");
            var report = new List<string>();
            if (at > 0) RemoveOthers(home, args[at + 1].Split(','), report);
            int left = Remove(home);
            report.Insert(0, left == 0 ? AppName + ": removed" : AppName + ": removed, but " + left + " of its files couldn't be deleted. They're in " + home);
            if (!quiet) MessageBox.Show(string.Join("\n\n", report.ToArray()), "Uninstall");
            return left == 0 ? 0 : 1;
        }
        catch (Exception error)
        {
            if (!quiet) MessageBox.Show("Uninstalling stopped:\n" + error.Message, AppName);
            return 1;
        }
    }

    // ---- the other programs ----------------------------------------------------------------------
    static string PythonSetup(string home)
    {
        string folder = Path.Combine(home, "offline");
        string[] found = Directory.Exists(folder) ? Directory.GetFiles(folder, "python-*-amd64.exe") : new string[0];
        return found.Length > 0 ? found[0] : null;
    }

    internal static string PythonVersion(string home)
    {
        string setup = PythonSetup(home);
        return setup == null ? "" : Path.GetFileName(setup).Split('-')[1];
    }

    // Only the very version this setup brings: any other Python was put there by someone else.
    internal static bool HavePython(string home)
    {
        string setup = PythonSetup(home);
        return setup != null && FindEntry(Registry.CurrentUser, "Python " + PythonVersion(home) + " (") != null;
    }

    internal static string FindEntry(RegistryKey root, string start)
    {
        using (RegistryKey all = root.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Uninstall"))
            if (all != null)
                foreach (string name in all.GetSubKeyNames())
                    using (RegistryKey entry = all.OpenSubKey(name))
                        if (entry != null && ((entry.GetValue("DisplayName") as string) ?? "").StartsWith(start))
                            return name;
        return null;
    }

    internal static string ViGEmEntry()
    {
        string name = FindEntry(Registry.LocalMachine, "Nefarius Virtual Gamepad Emulation Bus Driver") ?? FindEntry(Registry.LocalMachine, "ViGEm Bus Driver");
        return name != null && name.StartsWith("{") ? name : null;
    }

    internal static bool HaveHidusbf()
    {
        using (RegistryKey key = Registry.LocalMachine.OpenSubKey(@"SYSTEM\CurrentControlSet\Services\hidusbf")) return key != null;
    }

    internal static bool HaveWinUsb()
    {
        using (RegistryKey all = Registry.LocalMachine.OpenSubKey(@"SYSTEM\CurrentControlSet\Enum\USB\VID_057E&PID_0337"))
            if (all != null)
                foreach (string name in all.GetSubKeyNames())
                    using (RegistryKey one = all.OpenSubKey(name))
                        if (one != null && string.Equals(one.GetValue("Service") as string, "WinUSB", StringComparison.OrdinalIgnoreCase))
                            return true;
        return false;
    }

    static void RemoveOthers(string home, string[] names, List<string> report)
    {
        // The drivers first: taking them out uses Python and one of the app's own files.
        var drivers = new List<string>();
        foreach (string name in names) if (name == "hidusbf" || name == "winusb") drivers.Add(name);
        if (drivers.Count > 0)
        {
            string result = Path.Combine(Path.GetTempPath(), Id + "-drivers.txt");
            string problem = null;
            try
            {
                File.Delete(result);
                string launcher = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "Python", "Launcher", "pyw.exe");
                var start = new ProcessStartInfo(File.Exists(launcher) ? launcher : "pyw.exe",
                    "\"" + Path.Combine(home, "remove_drivers.py") + "\" \"" + result + "\" " + string.Join(" ", drivers.ToArray()))
                    { UseShellExecute = true, Verb = "runas", WorkingDirectory = home };
                using (Process work = Process.Start(start)) work.WaitForExit();
            }
            catch (Exception error) { problem = error.Message; }
            var said = new List<string>(File.Exists(result) ? File.ReadAllLines(result) : new string[0]);
            foreach (string name in drivers)
            {
                string title = name == "hidusbf" ? "HIDUSBF" : "The adapter's USB driver";
                string line = said.Find(delegate(string l) { return l.StartsWith(name + " "); });
                if (line == null) report.Add(title + ": not removed. " + (problem ?? "The removal didn't finish."));
                else report.Add(title + (line == name + " ok" ? ": removed" : " " + line.Substring(name.Length + 1)));
            }
            Delete(result);
        }
        if (Array.IndexOf(names, "vigem") >= 0)
        {
            string code = ViGEmEntry();
            if (code != null) Run("msiexec", "/x " + code + " /passive /norestart", "ViGEmBus", report);
            report.Add("ViGEmBus: " + (ViGEmEntry() == null ? "removed" : "not removed. You can still do it in Windows Settings > Apps."));
        }
        if (Array.IndexOf(names, "python") >= 0)
        {
            if (HavePython(home)) Run(PythonSetup(home), "/uninstall /passive", "Python", report);
            report.Add("Python: " + (!HavePython(home) ? "removed" : "not removed. You can still do it in Windows Settings > Apps."));
        }
    }

    static void Run(string program, string line, string title, List<string> report)
    {
        try { using (Process work = Process.Start(new ProcessStartInfo(program, line) { UseShellExecute = false })) work.WaitForExit(); }
        catch (Exception error) { report.Add(title + ": " + error.Message); }
    }

    // ---- the app itself --------------------------------------------------------------------------
    static int Remove(string home)
    {
        int left = 0;
        string inside = home.TrimEnd('\\') + "\\";
        string list = Path.Combine(home, "installed-files.txt");
        foreach (string name in File.ReadAllLines(list))
        {
            string path = Path.GetFullPath(Path.Combine(home, name));
            if (name.Trim() != "" && path.StartsWith(inside, StringComparison.OrdinalIgnoreCase))
                left += Delete(path);
        }
        // made by the app while it ran
        foreach (string name in new[] { "polling.log", "polling_defaults.json" }) left += Delete(Path.Combine(home, name));
        if (Directory.Exists(home))
            foreach (string path in Directory.GetFiles(home, "GameCube adapter report *.txt")) left += Delete(path);
        foreach (string name in new[] { "__pycache__", "hidusbf", "logs" })
            if (Directory.Exists(Path.Combine(home, name)))
                try { Directory.Delete(Path.Combine(home, name), true); } catch (Exception) { left++; }
        if (left == 0) left += Delete(list);
        RemoveIfEmpty(Path.Combine(home, "offline"));
        RemoveIfEmpty(home);                                    // anything else in there is the user's: it stays

        string local = Environment.GetEnvironmentVariable("LOCALAPPDATA");
        if (!string.IsNullOrEmpty(local))
        {
            string data = Path.Combine(local, Id);
            foreach (string name in new[] { "polling_defaults.json", "errors.log", "crash.log", "setup.log" }) Delete(Path.Combine(data, name));
            RemoveIfEmpty(data);
        }
        foreach (Environment.SpecialFolder place in new[] { Environment.SpecialFolder.Programs, Environment.SpecialFolder.DesktopDirectory })
        {
            string link = Path.Combine(Environment.GetFolderPath(place), AppName + ".lnk");
            if (File.Exists(link) && Target(link).StartsWith(inside, StringComparison.OrdinalIgnoreCase)) Delete(link);
        }
        string key = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\" + Id;
        using (RegistryKey entry = Registry.CurrentUser.OpenSubKey(key))
            if (entry == null || !string.Equals(entry.GetValue("InstallLocation") as string, home, StringComparison.OrdinalIgnoreCase))
                return left;                                    // the entry belongs to a copy in another folder
        Registry.CurrentUser.DeleteSubKeyTree(key, false);
        return left;
    }

    static int Delete(string path)
    {
        for (int attempt = 0; File.Exists(path); attempt++)
        {
            try { File.Delete(path); }
            catch (Exception) { if (attempt == 5) return 1; Thread.Sleep(300); }
        }
        return 0;
    }

    static void RemoveIfEmpty(string folder)
    {
        try { if (Directory.Exists(folder) && Directory.GetFileSystemEntries(folder).Length == 0) Directory.Delete(folder); }
        catch (Exception) { }
    }

    static string Target(string link)
    {
        Type kind = Type.GetTypeFromProgID("WScript.Shell");
        object shortcut = kind.InvokeMember("CreateShortcut", System.Reflection.BindingFlags.InvokeMethod, null, Activator.CreateInstance(kind), new object[] { link });
        return (string)shortcut.GetType().InvokeMember("TargetPath", System.Reflection.BindingFlags.GetProperty, null, shortcut, null);
    }
}

class Choice : Form
{
    readonly List<CheckBox> boxes = new List<CheckBox>();

    public Choice(string home)
    {
        Text = "Uninstall GameCube Adapter as Xbox Controllers";
        Font = new Font("Segoe UI", 10);
        BackColor = Color.FromArgb(30, 31, 37);
        ForeColor = Color.White;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = MinimizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        Add(new Label { Text = "Remove the app from this PC?", Font = new Font("Segoe UI", 13, FontStyle.Bold) }, 20, 16);
        Add(new Label { Text = "The app, its settings and its shortcuts are removed, with Zadig and the other setup files\nin its folder. Also remove these? Leave a box empty if another program uses it.", ForeColor = Dim }, 21, 48);
        int top = 98;
        Offer(ref top, "vigem", "ViGEmBus", "The driver for virtual Xbox controllers. Some other controller apps use it too.", Uninstaller.ViGEmEntry() != null);
        Offer(ref top, "hidusbf", "HIDUSBF", "The faster polling. Taken off every device that uses it, mice included.", Uninstaller.HaveHidusbf());
        Offer(ref top, "winusb", "The adapter's USB driver (WinUSB, from Zadig)", "Melee Unlocked and Dolphin need it to read your GameCube adapter.", Uninstaller.HaveWinUsb());
        Offer(ref top, "python", "Python " + Uninstaller.PythonVersion(home), "Only the version this setup brings. Any other Python stays.", Uninstaller.HavePython(home));
        var go = new Button { Text = "Uninstall", Width = 130, Height = 36, BackColor = Color.FromArgb(190, 60, 60), FlatStyle = FlatStyle.Flat, DialogResult = DialogResult.OK };
        var cancel = new Button { Text = "Cancel", Width = 92, Height = 36, BackColor = Color.White, ForeColor = Color.Black, DialogResult = DialogResult.Cancel };
        Add(cancel, 336, top + 6);
        Add(go, 438, top + 6);
        ClientSize = new Size(590, top + 58);
        CancelButton = cancel;
    }

    static readonly Color Dim = Color.FromArgb(190, 193, 204);

    void Add(Control control, int left, int top)
    {
        control.Left = left;
        control.Top = top;
        if (control is Label) control.AutoSize = true;
        Controls.Add(control);
    }

    void Offer(ref int top, string key, string name, string what, bool here)
    {
        var box = new CheckBox { Text = here ? name : "", Name = key, AutoSize = true, Enabled = here, Font = new Font("Segoe UI", 10, FontStyle.Bold) };
        boxes.Add(box);
        Add(box, 24, top);
        if (!here) Add(new Label { Text = name + "  (not on this PC)", ForeColor = Dim }, 42, top);
        Add(new Label { Text = what, ForeColor = Dim, Font = new Font("Segoe UI", 9) }, 42, top + 23);
        top += 50;
    }

    public string Picked()
    {
        var names = new List<string>();
        foreach (CheckBox box in boxes) if (box.Checked) names.Add(box.Name);
        return string.Join(",", names.ToArray());
    }
}
