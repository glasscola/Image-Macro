// Image Macro single-file starter (built by release/build_release.py with the
// C# compiler that ships with Windows; no extra install).
//
// The program itself is a folder build packed inside this exe as a ZIP. The
// first start unpacks it once to %LOCALAPPDATA%\ImageMacro\app\<version>;
// every later start runs it from there at once (no unpacking per start, no
// temporary folders). Older versions there are removed when not in use.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("Image Macro")]
[assembly: AssemblyDescription("Image Macro")]
[assembly: AssemblyCompany("glasscola")]
[assembly: AssemblyProduct("Image Macro")]
[assembly: AssemblyCopyright("glasscola")]
[assembly: AssemblyVersion("@NUMBER@.0.0.0")]
[assembly: AssemblyFileVersion("@NUMBER@.0.0.0")]
[assembly: AssemblyInformationalVersion("@VERSION@")]

static class Launcher
{
    const string Version = "@VERSION@";
    const string ProgramName = "Image Macro.exe";
    const string Ready = ".ready";

    [STAThread]
    static int Main(string[] args)
    {
        string root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                   "ImageMacro", "app");
        string target = Path.Combine(root, Version);
        string program = Path.Combine(target, ProgramName);
        if (!IsReady(target, program))
        {
            string problem = PrepareWithWindow(root, target);
            if (problem != null || !IsReady(target, program))
            {
                MessageBox.Show(problem ?? "Image Macro를 준비하지 못했습니다. 디스크 공간을 확인한 뒤 다시 실행하세요.",
                                "Image Macro", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return 1;
            }
        }
        RemoveOld(root, target);
        try
        {
            var start = new ProcessStartInfo(program, JoinArguments(args));
            start.UseShellExecute = false;
            start.WorkingDirectory = Environment.CurrentDirectory;
            Process.Start(start);
            return 0;
        }
        catch (Exception)
        {
            MessageBox.Show("Image Macro를 시작하지 못했습니다. 백신 프로그램이 막았는지 확인한 뒤 다시 실행하세요.",
                            "Image Macro", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return 1;
        }
    }

    static bool IsReady(string target, string program)
    {
        return File.Exists(program) && File.Exists(Path.Combine(target, Ready));
    }

    // First start only: unpack while a small window says what is happening.
    static string PrepareWithWindow(string root, string target)
    {
        string problem = null;
        var form = new Form();
        form.Text = "Image Macro";
        form.FormBorderStyle = FormBorderStyle.FixedDialog;
        form.MaximizeBox = false;
        form.MinimizeBox = false;
        form.StartPosition = FormStartPosition.CenterScreen;
        form.ClientSize = new Size(360, 90);
        form.AutoScaleMode = AutoScaleMode.Dpi;
        try { form.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch (Exception) { }
        var label = new Label();
        label.Text = "처음 실행 준비 중입니다. 잠시만 기다려 주세요.";
        label.Dock = DockStyle.Fill;
        label.TextAlign = ContentAlignment.MiddleCenter;
        label.Font = new Font("Malgun Gothic", 10f);
        form.Controls.Add(label);
        form.Shown += delegate
        {
            var worker = new Thread(delegate ()
            {
                problem = Prepare(root, target);
                try { form.BeginInvoke((MethodInvoker)delegate { form.Close(); }); } catch (Exception) { }
            });
            worker.IsBackground = true;
            worker.Start();
        };
        Application.EnableVisualStyles();
        Application.Run(form);
        return problem;
    }

    static string Prepare(string root, string target)
    {
        string temp = target + ".unpack" + Process.GetCurrentProcess().Id;
        try
        {
            Directory.CreateDirectory(root);
            if (Directory.Exists(temp)) Directory.Delete(temp, true);
            using (Stream payload = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
            using (var zip = new ZipArchive(payload, ZipArchiveMode.Read))
            {
                zip.ExtractToDirectory(temp);
            }
            File.WriteAllText(Path.Combine(temp, Ready), Version, Encoding.UTF8);
            if (Directory.Exists(target))
            {
                // An earlier unpack that did not finish: move it aside first.
                if (IsReady(target, Path.Combine(target, ProgramName))) { TryDelete(temp); return null; }
                string aside = target + ".old" + DateTime.Now.Ticks;
                Directory.Move(target, aside);
                TryDelete(aside);
            }
            try
            {
                Directory.Move(temp, target);
            }
            catch (IOException)
            {
                // Another start finished first: use that one.
                TryDelete(temp);
                if (!IsReady(target, Path.Combine(target, ProgramName))) throw;
            }
            return null;
        }
        catch (UnauthorizedAccessException)
        {
            TryDelete(temp);
            return "Image Macro를 준비할 권한이 없습니다. 백신 프로그램이 막았는지 확인한 뒤 다시 실행하세요.";
        }
        catch (IOException)
        {
            TryDelete(temp);
            return "Image Macro를 준비하지 못했습니다. 디스크 공간을 확인한 뒤 다시 실행하세요.";
        }
    }

    // Other versions and unfinished unpacks. A folder whose files are in use
    // (that version is running) cannot be renamed, so it is left alone.
    static void RemoveOld(string root, string target)
    {
        try
        {
            foreach (string folder in Directory.GetDirectories(root))
            {
                if (string.Equals(folder, target, StringComparison.OrdinalIgnoreCase)) continue;
                string name = Path.GetFileName(folder);
                // Another first start may still be unpacking: leave those for an hour.
                if (name.Contains(".unpack") && DateTime.Now - Directory.GetLastWriteTime(folder) < TimeSpan.FromHours(1)) continue;
                string aside = name.Contains(".old") ? folder : folder + ".old" + DateTime.Now.Ticks;
                try
                {
                    if (aside != folder) Directory.Move(folder, aside);
                }
                catch (Exception) { continue; }
                TryDelete(aside);
            }
        }
        catch (Exception) { }
    }

    static void TryDelete(string folder)
    {
        try { if (Directory.Exists(folder)) Directory.Delete(folder, true); } catch (Exception) { }
    }

    // Windows command-line quoting (CommandLineToArgvW rules).
    static string JoinArguments(string[] args)
    {
        var line = new StringBuilder();
        foreach (string arg in args)
        {
            if (line.Length > 0) line.Append(' ');
            if (arg.Length > 0 && arg.IndexOfAny(new[] { ' ', '\t', '"' }) < 0) { line.Append(arg); continue; }
            line.Append('"');
            int slashes = 0;
            foreach (char c in arg)
            {
                if (c == '\\') { slashes++; continue; }
                if (c == '"') { line.Append('\\', slashes * 2 + 1); line.Append('"'); slashes = 0; continue; }
                line.Append('\\', slashes); slashes = 0; line.Append(c);
            }
            line.Append('\\', slashes * 2);
            line.Append('"');
        }
        return line.ToString();
    }
}
