using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

internal static class Launcher
{
    [STAThread]
    private static void Main()
    {
        string app = AppDomain.CurrentDomain.BaseDirectory;
        string python = Path.GetFullPath(Path.Combine(app, @"..\검증\.venv\Scripts\pythonw.exe"));
        string script = Path.Combine(app, "desktop.pyw");
        try
        {
            if (!File.Exists(python) || !File.Exists(script))
                throw new FileNotFoundException("작업책상의 검증 환경과 프로그램 폴더를 확인하세요.");
            Process.Start(new ProcessStartInfo(python, "-X utf8 \"" + script + "\"") {
                WorkingDirectory = app, UseShellExecute = false, CreateNoWindow = true
            });
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, "로컬 전사", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }
}
