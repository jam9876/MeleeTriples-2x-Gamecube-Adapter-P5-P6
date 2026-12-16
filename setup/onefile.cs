// The whole app in one .exe. The first time it's opened (and after an update) it unpacks itself into
// %LOCALAPPDATA%\GameCubeX2, which takes a few seconds; after that it opens straight away.
// setup\build_portable.py compiles this with two resources: payload.zip and build.txt.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

static class OneFile
{
    const string Title = "GameCube Adapter as Xbox Controllers";

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern IntPtr FindWindow(string className, string windowName);

    static Stream Resource(string name)
    {
        return Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
    }

    [STAThread]
    static int Main()
    {
        Application.EnableVisualStyles();
        string local = Environment.GetEnvironmentVariable("LOCALAPPDATA");
        if (string.IsNullOrEmpty(local))
            local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        string home = Path.Combine(local, "GameCubeX2");
        string marker = Path.Combine(home, "build.txt");
        string python = Path.Combine(home, "python", "pythonw.exe");
        string gui = Path.Combine(home, "xbox_gui.pyw");
        string build;
        using (var reader = new StreamReader(Resource("build.txt"))) build = reader.ReadToEnd();

        using (var one = new Mutex(false, "GameCubeX2-unpacking"))
        {
            try { one.WaitOne(); } catch (AbandonedMutexException) { }
            try
            {
                bool ready = File.Exists(marker) && File.Exists(python) && File.Exists(gui)
                             && File.ReadAllText(marker) == build;
                // An open copy holds its files: bring that one up, and update the next time.
                bool open = File.Exists(python) && FindWindow("GameCubeXboxTrayWindow", null) != IntPtr.Zero;
                if (!ready && !open)
                {
                    Exception problem = Unpack(home, marker, build);
                    if (problem != null)
                    {
                        MessageBox.Show("The app couldn't be set up in\n" + home + "\n\n" + problem.Message +
                                        "\n\nIf it's already open, close it and try again.", Title);
                        return 1;
                    }
                }
                var info = new ProcessStartInfo(python, "\"" + gui + "\"");
                info.UseShellExecute = false;
                info.WorkingDirectory = home;
                Process.Start(info);
                return 0;
            }
            catch (Exception problem)
            {
                MessageBox.Show("The app couldn't be opened.\n\n" + problem.Message, Title);
                return 1;
            }
            finally { one.ReleaseMutex(); }
        }
    }

    static Exception Unpack(string home, string marker, string build)
    {
        Exception problem = null;
        var bar = new ProgressBar { Left = 20, Top = 48, Width = 340, Height = 18 };
        var form = new Form
        {
            Text = Title, ClientSize = new Size(380, 88), FormBorderStyle = FormBorderStyle.FixedDialog,
            StartPosition = FormStartPosition.CenterScreen, MaximizeBox = false, MinimizeBox = false, ControlBox = false,
            Font = new Font("Segoe UI", 10), Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath)
        };
        form.Controls.Add(new Label { Text = "Getting ready. This only happens the first time.", Left = 18, Top = 16, AutoSize = true });
        form.Controls.Add(bar);
        form.Shown += delegate
        {
            var work = new Thread(delegate()
            {
                try
                {
                    Directory.CreateDirectory(home);
                    if (File.Exists(marker)) File.Delete(marker);      // half an update must not count as done
                    using (var zip = new ZipArchive(Resource("payload.zip"), ZipArchiveMode.Read))
                    {
                        int done = 0, all = zip.Entries.Count;
                        foreach (ZipArchiveEntry entry in zip.Entries)
                        {
                            string path = Path.Combine(home, entry.FullName.Replace('/', '\\'));
                            Directory.CreateDirectory(Path.GetDirectoryName(path));
                            entry.ExtractToFile(path, true);
                            int percent = ++done * 100 / all;
                            form.BeginInvoke((Action)delegate { bar.Value = percent; });
                        }
                    }
                    File.WriteAllText(marker, build);
                }
                catch (Exception error) { problem = error; }
                form.BeginInvoke((Action)form.Close);
            });
            work.IsBackground = true;
            work.Start();
        };
        Application.Run(form);
        return problem;
    }
}
