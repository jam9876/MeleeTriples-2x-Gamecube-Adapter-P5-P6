// The installer window. setup\build.py compiles this with payload.zip (the app folder) inside.
// Installs for this user only, into %LOCALAPPDATA%\GameCubeXbox. Saved polling rates are kept.
//   GameCubeXboxSetup.exe /extract FOLDER      only unpacks
using System;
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

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern IntPtr FindWindow(string className, string windowName);

    readonly string home = Path.Combine(LocalFolder(), "GameCubeXbox");
    readonly Label title = new Label { Left = 100, Top = 18, AutoSize = true, MaximumSize = new Size(340, 0), Font = new Font("Segoe UI", 13, FontStyle.Bold), ForeColor = Color.White };
    readonly Label text = new Label { Left = 102, Top = 72, Width = 340, Height = 62, ForeColor = Color.FromArgb(190, 193, 204) };
    readonly ProgressBar bar = new ProgressBar { Left = 24, Top = 166, Width = 418, Height = 12, Visible = false };
    readonly Button go = new Button { Left = 302, Top = 192, Width = 140, Height = 36, Text = "Install", BackColor = Color.FromArgb(47, 158, 85), ForeColor = Color.White, FlatStyle = FlatStyle.Flat };
    readonly Button cancel = new Button { Left = 200, Top = 192, Width = 92, Height = 36, Text = "Cancel", BackColor = Color.White, ForeColor = Color.Black };
    readonly CheckBox desktop = new CheckBox { Left = 104, Top = 136, AutoSize = true, Text = "Put a shortcut on my Desktop", ForeColor = Color.White };
    bool working, installed, wantDesktop;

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
        Application.Run(new Installer());
        return 0;
    }

    Installer()
    {
        Text = "GameCube Adapter Setup";
        Font = new Font("Segoe UI", 10);
        BackColor = Color.FromArgb(30, 31, 37);
        ClientSize = new Size(466, 246);
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        var picture = new PictureBox { Left = 24, Top = 20, Width = 64, Height = 64, SizeMode = PictureBoxSizeMode.Zoom };
        using (Stream icon = Resource("icon.ico")) picture.Image = new Icon(icon, 64, 64).ToBitmap();
        Controls.AddRange(new Control[] { picture, title, text, desktop, bar, go, cancel });
        title.Text = AppName;
        text.Text = "Installs the app and adds it to your Start menu. It also installs Python and the Xbox controller driver if this PC doesn't have them.";
        AcceptButton = go;
        go.Click += delegate { if (installed) OpenApp(); else StartInstall(); };
        cancel.Click += delegate { Close(); };
        FormClosing += delegate(object sender, FormClosingEventArgs e) { if (working) e.Cancel = true; };
    }

    static Stream Resource(string name)
    {
        return Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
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
        go.Enabled = cancel.Enabled = false;
        wantDesktop = desktop.Checked;
        desktop.Visible = false;
        text.Height = 84;
        bar.Visible = true;
        var work = new Thread(Install);
        work.SetApartmentState(ApartmentState.STA);       // the shortcut maker needs it
        work.IsBackground = true;
        work.Start();
    }

    void Install()
    {
        string problem = null, note = "";
        try
        {
            Say("Copying the app...", 0);
            Unpack(home, delegate(int percent) { Say("Copying the app...", percent); });
            if (!HavePython())
            {
                Say("Installing Python. This can take a minute or two...", -1);
                string[] found = Directory.Exists(Path.Combine(home, "offline"))
                    ? Directory.GetFiles(Path.Combine(home, "offline"), "python-*-amd64.exe") : new string[0];
                if (found.Length > 0)
                    using (Process python = Process.Start(new ProcessStartInfo(found[0],
                        "/passive InstallAllUsers=0 PrependPath=1 Include_launcher=1") { UseShellExecute = false }))
                        python.WaitForExit();
                if (!HavePython())
                    throw new Exception("Python couldn't be installed. Get it from python.org/downloads, then run this again.");
            }
            string driver = Path.Combine(home, "ViGEmBusSetup_x64.msi");
            if (!HaveDriver() && File.Exists(driver))
            {
                Say("Installing the Xbox controller driver. Follow its window to the end, and say Yes when Windows asks.", -1);
                using (Process msi = Process.Start(new ProcessStartInfo("msiexec", "/i \"" + driver + "\"") { UseShellExecute = false }))
                    msi.WaitForExit();
                if (!HaveDriver())
                    note = " The Xbox controller driver wasn't installed; the app has a button for it.";
            }
            Say("Finishing...", 100);
            try
            {
                MakeShortcut(Environment.SpecialFolder.Programs);
                if (wantDesktop) MakeShortcut(Environment.SpecialFolder.DesktopDirectory);
            }
            catch (Exception) { note += " A shortcut couldn't be made; the app is in " + home + "."; }
        }
        catch (Exception error) { problem = error.Message; }
        Invoke((Action)delegate
        {
            working = false;
            bar.Visible = false;
            go.Enabled = cancel.Enabled = true;
            installed = problem == null;
            title.Text = installed ? "Installed!" : "That didn't work";
            text.Text = installed ? "You can open it any time from " + (wantDesktop ? "your Desktop or the Start menu." : "the Start menu.") + note : problem;
            go.Text = installed ? "Open the app" : "Try again";
            cancel.Text = "Close";
            Activate();
        });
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
