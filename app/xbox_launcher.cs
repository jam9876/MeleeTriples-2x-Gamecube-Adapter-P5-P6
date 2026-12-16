using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

static class Launcher
{
    [STAThread]
    static int Main()
    {
        string here = AppDomain.CurrentDomain.BaseDirectory;
        string gui = Path.Combine(here, "xbox_gui.pyw");
        if (!File.Exists(gui))
        {
            MessageBox.Show("Some of this program's files are missing. If you opened it from inside a zip, extract the whole folder first.",
                            "GameCube adapter as Xbox controllers");
            return 1;
        }
        string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        string[] tries = { Path.Combine(here, "python", "pythonw.exe"),      // the portable version brings its own
                           "pyw.exe", Path.Combine(local, "Programs", "Python", "Launcher", "pyw.exe"), "pythonw.exe" };
        foreach (string exe in tries)
        {
            try
            {
                var info = new ProcessStartInfo(exe, "\"" + gui + "\"");
                info.UseShellExecute = false;
                info.WorkingDirectory = here;
                Process.Start(info);
                return 0;
            }
            catch (Exception) { }
        }
        MessageBox.Show("Python was not found. Run GameCubeXboxSetup.bat once; it installs Python.",
                        "GameCube adapter as Xbox controllers");
        return 1;
    }
}
