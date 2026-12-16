// The installer window. setup\build.py compiles this with payload.zip (the app folder) inside.
// It names every program it brings, what each is for, and the folder the app goes into:
// %LOCALAPPDATA%\Programs unless another is picked, or where the app already is. Saved polling rates are kept.
//   GameCubeXboxSetup.exe /quiet [/desktop] [/dir FOLDER]     installs without a window (not ViGEmBus, which asks)
//   GameCubeXboxSetup.exe /extract FOLDER                     only unpacks
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

class Installer : Form
{
    const string AppName = "GameCube Adapter as Xbox Controllers";
    const string Id = "GameCubeAdapterToXbox";
    const string Page = "https://github.com/jam9876/MeleeTriples-2x-Gamecube-Adapter-P5-P6";

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern IntPtr FindWindow(string className, string windowName);

    static readonly Color Back = Color.FromArgb(30, 31, 37), Card = Color.FromArgb(42, 44, 52),
        Dim = Color.FromArgb(190, 193, 204), Green = Color.FromArgb(47, 158, 85), Light = Color.FromArgb(120, 220, 155);

    string home;
    readonly Label title = new Label { Left = 88, Top = 16, AutoSize = true, Font = new Font("Segoe UI", 13, FontStyle.Bold), ForeColor = Color.White };
    readonly Label text = new Label { Left = 90, Top = 46, Width = 486, Height = 44, ForeColor = Dim };
    readonly Dictionary<string, Label> states = new Dictionary<string, Label>();
    readonly TextBox folder = new TextBox { Left = 24, Top = 414, Width = 456, ReadOnly = true, BackColor = Card, ForeColor = Color.White, BorderStyle = BorderStyle.FixedSingle };
    readonly Button change = new Button { Left = 488, Top = 412, Width = 88, Height = 28, Text = "Change...", BackColor = Color.White, ForeColor = Color.Black };
    readonly CheckBox desktop = new CheckBox { Left = 25, Top = 448, AutoSize = true, Text = "Put a shortcut on my Desktop", ForeColor = Color.White };
    readonly ProgressBar bar = new ProgressBar { Left = 24, Top = 454, Width = 552, Height = 12, Visible = false };
    readonly Button go = new Button { Left = 436, Top = 482, Width = 140, Height = 36, Text = "Install", BackColor = Green, ForeColor = Color.White, FlatStyle = FlatStyle.Flat };
    readonly Button cancel = new Button { Left = 334, Top = 482, Width = 92, Height = 36, Text = "Cancel", BackColor = Color.White, ForeColor = Color.Black };
    bool working, installed, wantDesktop, quiet;
    string note = "";

    static string LocalFolder()
    {
        string local = Environment.GetEnvironmentVariable("LOCALAPPDATA");
        return string.IsNullOrEmpty(local) ? Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData) : local;
    }

    [STAThread]
    static int Main(string[] args)
    {
        if (args.Length == 2 && args[0].ToLowerInvariant() == "/extract")
        {
            Unpack(args[1], delegate { });
            return 0;
        }
        Application.EnableVisualStyles();
        var setup = new Installer();
        if (!Array.Exists(args, delegate(string a) { return a.ToLowerInvariant() == "/quiet"; }))
        {
            Application.Run(setup);
            return 0;
        }
        if (FindWindow("GameCubeXboxTrayWindow", null) != IntPtr.Zero) return 3;      // the app is open
        setup.quiet = true;
        setup.wantDesktop = Array.IndexOf(args, "/desktop") >= 0;
        int at = Array.IndexOf(args, "/dir");
        if (at >= 0 && at + 1 < args.Length) setup.home = AppFolder(Path.GetFullPath(args[at + 1]));
        return setup.Work() == null ? 0 : 1;
    }

    Installer()
    {
        Text = "GameCube Adapter Setup " + Application.ProductVersion;
        Font = new Font("Segoe UI", 10);
        BackColor = Back;
        ClientSize = new Size(600, 536);
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        var picture = new PictureBox { Left = 20, Top = 16, Width = 56, Height = 56, SizeMode = PictureBoxSizeMode.Zoom };
        using (Stream icon = Resource("icon.ico")) picture.Image = new Icon(icon, 64, 64).ToBitmap();
        title.Text = AppName;
        text.Text = "Here is everything this setup brings. Nothing is installed until you press Install.";
        Controls.AddRange(new Control[] { picture, title, text, folder, change, desktop, bar, go, cancel });
        Controls.Add(new Label { Left = 22, Top = 392, AutoSize = true, Text = "The app goes into this folder:", ForeColor = Dim });

        home = DefaultFolder();
        int top = 92;
        AddPart(ref top, "app", AppName, "The app itself.");
        AddPart(ref top, "python", "Python" + Version("offline/python-"), "Runs the app. By the Python Software Foundation.");
        AddPart(ref top, "vigem", "ViGEmBus", "The driver that creates the virtual Xbox controllers. By Nefarius.");
        AddPart(ref top, "zadig", "Zadig" + Version("zadig-"), "Gives your GameCube adapter its USB driver (WinUSB). By Akeo Consulting.");
        AddPart(ref top, "hidusbf", "HIDUSBF", "Optional: polls your adapter faster, up to 1000 Hz. By LordOfMice.");
        Controls.Add(new Label { Left = 22, Top = top + 2, Width = 556, Height = 38, ForeColor = Dim, Font = new Font("Segoe UI", 9),
            Text = "\"Included\" programs are only copied into the app's folder. They change nothing on this PC until you open them with their buttons in the app." });
        ShowStates();
        change.Click += delegate { PickFolder(); };
        AcceptButton = go;
        go.Click += delegate { if (installed) OpenApp(); else StartInstall(); };
        cancel.Click += delegate { Close(); };
        FormClosing += delegate(object sender, FormClosingEventArgs e) { if (working) e.Cancel = true; };
    }

    static Stream Resource(string name)
    {
        return Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
    }

    void AddPart(ref int top, string key, string name, string what)
    {
        var card = new Panel { Left = 24, Top = top, Width = 552, Height = 46, BackColor = Card };
        card.Controls.Add(new Label { Left = 10, Top = 4, AutoSize = true, Text = name, ForeColor = Color.White, Font = new Font("Segoe UI", 10, FontStyle.Bold) });
        card.Controls.Add(new Label { Left = 10, Top = 24, AutoSize = true, Text = what, ForeColor = Dim, Font = new Font("Segoe UI", 9) });
        var state = new Label { Left = 412, Top = 4, Width = 132, Height = 18, TextAlign = ContentAlignment.MiddleRight, Font = new Font("Segoe UI", 9) };
        card.Controls.Add(state);
        states[key] = state;
        Controls.Add(card);
        top += 51;
    }

    void SetState(string key, string state, bool done)
    {
        if (quiet) return;
        Action show = delegate { states[key].Text = state; states[key].ForeColor = done ? Light : Color.White; };
        if (InvokeRequired) Invoke(show); else show();
    }

    void ShowStates()
    {
        folder.Text = home;
        SetState("app", File.Exists(Path.Combine(home, "xbox_gui.pyw")) ? "Will update" : "Will install", false);
        SetState("python", HavePython() ? "Already on this PC" : "Will install", HavePython());
        SetState("vigem", HaveDriver() ? "Already on this PC" : "Will install", HaveDriver());
        SetState("zadig", "Included", false);
        bool hidusbf = File.Exists(Path.Combine(Environment.SystemDirectory, "drivers", "hidusbf.sys"));
        SetState("hidusbf", hidusbf ? "Already on this PC" : "Included", hidusbf);
    }

    // " 3.13.17" from the packed file's name, python-3.13.17-amd64.exe
    static string Version(string start)
    {
        using (var zip = new ZipArchive(Resource("payload.zip"), ZipArchiveMode.Read))
            foreach (ZipArchiveEntry entry in zip.Entries)
                if (entry.FullName.StartsWith(start))
                    return " " + entry.FullName.Substring(start.Length).Replace(".exe", "").Split('-')[0];
        return "";
    }

    static string DefaultFolder()
    {
        return InstalledFolder() ?? NewFolder();
    }

    // Where the app is now, so that an update goes to the same place.
    static string InstalledFolder()
    {
        using (RegistryKey key = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Uninstall\" + Id))
        {
            string place = key == null ? null : key.GetValue("InstallLocation") as string;
            return !string.IsNullOrEmpty(place) && File.Exists(Path.Combine(place, "xbox_gui.pyw")) ? place : null;
        }
    }

    // Windows' usual place for one user's programs: no administrator needed, and the app can write its logs there.
    static string NewFolder()
    {
        return Path.Combine(LocalFolder(), "Programs", AppName);
    }

    // A folder of its own, so the app's files don't get mixed up with what's already there.
    static string AppFolder(string place)
    {
        return File.Exists(Path.Combine(place, "xbox_gui.pyw")) ? place : Path.Combine(place, AppName);
    }

    void PickFolder()
    {
        using (var pick = new FolderBrowserDialog { Description = "Where should the app's folder go?", SelectedPath = Path.GetDirectoryName(home) })
            if (pick.ShowDialog(this) == DialogResult.OK)
            {
                home = AppFolder(pick.SelectedPath);
                ShowStates();
            }
    }

    static void Unpack(string folder, Action<int> progress)
    {
        using (var zip = new ZipArchive(Resource("payload.zip"), ZipArchiveMode.Read))
        {
            int done = 0;
            foreach (ZipArchiveEntry entry in zip.Entries)
            {
                string path = Path.Combine(folder, entry.FullName.Replace('/', '\\'));
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                entry.ExtractToFile(path, true);
                progress(++done * 100 / zip.Entries.Count);
            }
        }
    }

    static bool HavePython()
    {
        if (File.Exists(Path.Combine(LocalFolder(), "Programs", "Python", "Launcher", "pyw.exe"))) return true;
        foreach (string folder in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(';'))
        {
            try { if (folder.Trim() != "" && File.Exists(Path.Combine(folder.Trim(), "pyw.exe"))) return true; }
            catch (ArgumentException) { }
        }
        return false;
    }

    static bool HaveDriver()
    {
        using (RegistryKey key = Registry.LocalMachine.OpenSubKey(@"SYSTEM\CurrentControlSet\Services\ViGEmBus")) return key != null;
    }

    void Say(string message, int percent)
    {
        if (quiet) return;
        Invoke((Action)delegate
        {
            text.Text = message;
            bar.Style = percent < 0 ? ProgressBarStyle.Marquee : ProgressBarStyle.Continuous;
            if (percent >= 0) bar.Value = percent;
        });
    }

    void StartInstall()
    {
        if (FindWindow("GameCubeXboxTrayWindow", null) != IntPtr.Zero)
        {
            MessageBox.Show(this, "The app is open. Close it first (look for its icon by the clock), then press Install again.", Text);
            return;
        }
        working = true;
        go.Enabled = cancel.Enabled = change.Enabled = false;
        wantDesktop = desktop.Checked;
        desktop.Visible = false;
        bar.Visible = true;
        var work = new Thread(Install);
        work.SetApartmentState(ApartmentState.STA);       // the shortcut maker needs it
        work.IsBackground = true;
        work.Start();
    }

    void Install()
    {
        Finish(Work());
    }

    // Everything the setup does. Returns what went wrong, or null.
    string Work()
    {
        note = "";
        try
        {
            Log("Setup " + Application.ProductVersion + " into " + home);
            string copying = "Installing the app, with Zadig and HIDUSBF included...";
            SetState("app", "Installing...", false);
            Say(copying, 0);
            try { CopyApp(delegate(int percent) { Say(copying, percent); }); }
            catch (UnauthorizedAccessException) { throw new Exception("Windows doesn't allow installing into that folder. Press Change... and pick another one."); }
            SetState("app", "Installed", true);
            if (!HavePython())
            {
                SetState("python", "Installing...", false);
                Say("Installing Python, which runs the app. This can take a minute or two...", -1);
                string[] found = Directory.Exists(Path.Combine(home, "offline"))
                    ? Directory.GetFiles(Path.Combine(home, "offline"), "python-*-amd64.exe") : new string[0];
                if (found.Length > 0)
                    using (Process python = Process.Start(new ProcessStartInfo(found[0],
                        "/passive InstallAllUsers=0 PrependPath=1 Include_launcher=1") { UseShellExecute = false }))
                        python.WaitForExit();
                if (!HavePython())
                    throw new Exception("Python couldn't be installed. Get it from python.org/downloads, then run this again.");
                SetState("python", "Installed", true);
            }
            string driver = Path.Combine(home, "ViGEmBusSetup_x64.msi");
            if (quiet && !HaveDriver()) Log("ViGEmBus is not installed; the app has a button for it.");
            else if (!HaveDriver() && File.Exists(driver))
            {
                SetState("vigem", "Installing...", false);
                Say("Installing ViGEmBus, the Xbox controller driver. Follow its window to the end, and say Yes when Windows asks.", -1);
                using (Process msi = Process.Start(new ProcessStartInfo("msiexec", "/i \"" + driver + "\" /norestart") { UseShellExecute = false }))
                    msi.WaitForExit();
                if (!HaveDriver())
                    note = " ViGEmBus wasn't installed; the app has a button for it.";
                SetState("vigem", HaveDriver() ? "Installed" : "Not installed", HaveDriver());
            }
            Say("Finishing...", 100);
            try
            {
                MakeShortcut(Environment.SpecialFolder.Programs);
                if (wantDesktop) MakeShortcut(Environment.SpecialFolder.DesktopDirectory);
            }
            catch (Exception) { note += " A shortcut couldn't be made; the app is in " + home + "."; }
            Register();
            Log("Installed." + note);
            return null;
        }
        catch (Exception error)
        {
            Log("Failed: " + error);
            return error.Message + "\nDetails: " + Path.Combine(LocalFolder(), Id, "setup.log");
        }
    }

    void Finish(string problem)
    {
        Invoke((Action)delegate
        {
            working = false;
            bar.Visible = false;
            go.Enabled = cancel.Enabled = true;
            installed = problem == null;
            change.Enabled = desktop.Visible = !installed;
            if (!installed) ShowStates();
            title.Text = installed ? "Installed!" : "That didn't work";
            text.Text = installed ? "You can open it any time from " + (wantDesktop ? "your Desktop or the Start menu." : "the Start menu.") + " Keep its folder: the app runs from there." + note : problem;
            go.Text = installed ? "Open the app" : "Try again";
            cancel.Text = "Close";
            Activate();
        });
    }

    // Unpacks next to the installed files first, so a full disk or a damaged setup leaves them as they were.
    void CopyApp(Action<int> progress)
    {
        bool isNew = !Directory.Exists(home);
        string fresh = Path.Combine(home, ".unpacking"), list = Path.Combine(home, "installed-files.txt");
        try
        {
            Unpack(fresh, progress);
            var names = new List<string>();
            foreach (string path in Directory.GetFiles(fresh, "*", SearchOption.AllDirectories))
            {
                string name = path.Substring(fresh.Length + 1), target = Path.Combine(home, name);
                Directory.CreateDirectory(Path.GetDirectoryName(target));
                File.Copy(path, target, true);
                names.Add(name);
            }
            if (File.Exists(list))                                  // files that this version no longer has
                foreach (string old in File.ReadAllLines(list))
                {
                    string path = Path.GetFullPath(Path.Combine(home, old));
                    if (old.Trim() != "" && path.StartsWith(home + "\\", StringComparison.OrdinalIgnoreCase)
                        && !names.Exists(delegate(string n) { return string.Equals(n, old, StringComparison.OrdinalIgnoreCase); }))
                        File.Delete(path);
                }
            File.WriteAllLines(list, names.ToArray());
            Directory.Delete(fresh, true);
        }
        catch (Exception)
        {
            try { if (Directory.Exists(isNew ? home : fresh)) Directory.Delete(isNew ? home : fresh, true); } catch (Exception) { }
            throw;
        }
    }

    // The entry in Windows Settings > Apps.
    void Register()
    {
        long size = 0;
        foreach (string name in File.ReadAllLines(Path.Combine(home, "installed-files.txt")))
            size += new FileInfo(Path.Combine(home, name)).Length;
        var version = new Version(Application.ProductVersion);
        string remove = "\"" + Path.Combine(home, "Uninstall.exe") + "\"";
        using (RegistryKey key = Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\Uninstall\" + Id))
        {
            key.SetValue("DisplayName", AppName);
            key.SetValue("DisplayVersion", Application.ProductVersion);
            key.SetValue("VersionMajor", version.Major);
            key.SetValue("VersionMinor", version.Minor);
            key.SetValue("Publisher", Application.CompanyName);
            key.SetValue("DisplayIcon", Path.Combine(home, "icon.ico"));
            key.SetValue("InstallLocation", home);
            key.SetValue("InstallDate", DateTime.Now.ToString("yyyyMMdd"));
            key.SetValue("EstimatedSize", (int)(size / 1024));
            key.SetValue("URLInfoAbout", Page);
            key.SetValue("UninstallString", remove);
            key.SetValue("QuietUninstallString", remove + " /quiet");
            key.SetValue("NoModify", 1);
            key.SetValue("NoRepair", 1);
        }
    }

    static void Log(string line)
    {
        try
        {
            string data = Path.Combine(LocalFolder(), Id);
            Directory.CreateDirectory(data);
            File.AppendAllText(Path.Combine(data, "setup.log"), DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss ") + line + "\r\n");
        }
        catch (Exception) { }
    }

    void MakeShortcut(Environment.SpecialFolder place)
    {
        string exe = Path.Combine(home, AppName + ".exe");
        string link = Path.Combine(Environment.GetFolderPath(place), AppName + ".lnk");
        Type kind = Type.GetTypeFromProgID("WScript.Shell");
        object shell = Activator.CreateInstance(kind);
        object shortcut = kind.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { link });
        Type type = shortcut.GetType();
        type.InvokeMember("TargetPath", BindingFlags.SetProperty, null, shortcut, new object[] { exe });
        type.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, shortcut, new object[] { home });
        type.InvokeMember("Save", BindingFlags.InvokeMethod, null, shortcut, null);
    }

    void OpenApp()
    {
        try { Process.Start(new ProcessStartInfo(Path.Combine(home, AppName + ".exe")) { WorkingDirectory = home }); Close(); }
        catch (Exception error) { MessageBox.Show(this, error.Message, Text); }
    }
}
