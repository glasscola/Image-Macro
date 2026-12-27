// Image Macro single-file starter (built by release/build_release.py with the
// C# compiler that ships with Windows; no extra install).
//
// The program itself is a folder build packed inside this exe as a ZIP. The
// first start unpacks it once to %LOCALAPPDATA%\ImageMacro\app\<version>-<build>
// (12-24: with the version alone a newer build of v69 went on starting the old one);
// every later start runs it from there at once (no unpacking per start, no
// temporary folders). Older versions there are removed when not in use.
//
// 12-24: the files were unpacked beside that folder and the whole folder then
// renamed. An antivirus that was still reading one of the new files made the
// rename fail, and the user was told to check the disk space. Now they are
// unpacked where they stay, one start at a time (a named mutex), a file that is
// held is tried again, and '.ready' is written last: without it the folder is
// not used and the next start does it again.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.ComponentModel;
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
    const string Build = "@BUILD@";
    const string ProgramName = "Image Macro.exe";
    const string Ready = ".ready";
    const int Tries = 12;                    // 0.1 + 0.2 + ... seconds: about 8 s for one file
    const string Blocked = "다른 프로그램이 Image Macro 준비를 막고 있어요. 잠시 뒤 다시 실행하세요.\n\n계속되면 백신 프로그램에서 Image Macro를 허용해 주세요.";

    [STAThread]
    static int Main(string[] args)
    {
        string root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                   "ImageMacro", "app");
        string target = Path.Combine(root, Version + "-" + Build);
        string program = Path.Combine(target, ProgramName);
        if (!IsReady(target, program) || !IsWhole(target))
        {
            string problem = PrepareWithWindow(root, target);
            if (problem != null || !IsReady(target, program))
            {
                MessageBox.Show(problem ?? Blocked,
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
            StartProgram(start);
            return 0;
        }
        catch (Exception)
        {
            MessageBox.Show("Image Macro를 시작하지 못했어요. 백신 프로그램이 막았는지 확인한 뒤 다시 실행하세요.",
                            "Image Macro", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return 1;
        }
    }

    // A file just written may still be held for a moment.
    static void StartProgram(ProcessStartInfo start)
    {
        for (int n = 1; ; n++)
        {
            try { Process.Start(start); return; }
            catch (Win32Exception)
            {
                if (n >= 5) throw;
                Thread.Sleep(200 * n);
            }
        }
    }

    static bool IsReady(string target, string program)
    {
        return File.Exists(program) && File.Exists(Path.Combine(target, Ready));
    }

    // 12-26: a file an antivirus took away later, or one cut short by a power cut: only that one is unpacked again.
    // The start failed for good before, with the same exe downloaded again too.
    static bool IsWhole(string target)
    {
        try
        {
            using (Stream payload = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
            using (var zip = new ZipArchive(payload, ZipArchiveMode.Read))
                foreach (ZipArchiveEntry entry in zip.Entries)
                    if (entry.Name.Length > 0 && !IsThere(entry, Path.Combine(target, entry.FullName.Replace('/', '\\')))) return false;
        }
        catch (Exception) { }                // cannot tell: start it as before
        return true;
    }

    static bool IsThere(ZipArchiveEntry entry, string place)
    {
        var file = new FileInfo(place);
        return file.Exists && file.Length == entry.Length;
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
        form.ControlBox = false;             // it closes by itself; closed half way nothing would start
        form.StartPosition = FormStartPosition.CenterScreen;
        form.ClientSize = new Size(360, 110);
        form.AutoScaleMode = AutoScaleMode.Dpi;
        try { form.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch (Exception) { }
        var label = new Label();
        label.Text = "처음 실행 준비 중이에요. 잠시만 기다려 주세요.";
        label.Dock = DockStyle.Fill;
        label.TextAlign = ContentAlignment.MiddleCenter;
        label.Font = new Font("Malgun Gothic", 10f);
        var bar = new ProgressBar();
        bar.Dock = DockStyle.Bottom;
        bar.Height = 14;
        bar.Maximum = 100;
        form.Controls.Add(label);
        form.Controls.Add(bar);
        bool done = false;
        form.FormClosing += delegate (object sender, FormClosingEventArgs e)
        {
            if (!done && e.CloseReason == CloseReason.UserClosing) e.Cancel = true;      // Alt+F4
        };
        int shown = 0;
        Action<int> tell = delegate (int percent)
        {
            if (percent == shown) return;
            shown = percent;
            try { form.BeginInvoke((MethodInvoker)delegate { bar.Value = Math.Max(0, Math.Min(100, percent)); }); } catch (Exception) { }
        };
        form.Shown += delegate
        {
            var worker = new Thread(delegate ()
            {
                problem = Prepare(root, target, tell);
                done = true;
                try { form.BeginInvoke((MethodInvoker)delegate { form.Close(); }); } catch (Exception) { }
            });
            worker.IsBackground = true;
            worker.Start();
        };
        Application.EnableVisualStyles();
        Application.Run(form);
        return problem;
    }

    // Null when the program is ready to start, else what to tell the user.
    static string Prepare(string root, string target, Action<int> tell)
    {
        // Two starts at once: the second waits, then finds it ready.
        using (var one = new Mutex(false, "Local\\ImageMacro.Prepare." + Version + "-" + Build))
        {
            bool mine = false;
            try
            {
                try { mine = one.WaitOne(TimeSpan.FromMinutes(2)); }
                catch (AbandonedMutexException) { mine = true; }
                if (!mine) return Blocked;
                bool ready = IsReady(target, Path.Combine(target, ProgramName));
                if (ready && IsWhole(target)) return null;
                Unpack(target, tell, ready);
                return null;
            }
            catch (IOException error)
            {
                return IsDiskFull(error) ? NoRoom(target, 0) : Blocked;
            }
            catch (UnauthorizedAccessException) { return Blocked; }
            catch (NoRoomException error) { return NoRoom(target, error.Missing); }
            catch (Exception)
            {
                return "Image Macro 파일이 손상되었어요. 파일을 다시 받아 실행하세요.";
            }
            finally
            {
                if (mine) one.ReleaseMutex();
            }
        }
    }

    class NoRoomException : Exception
    {
        public long Missing;
    }

    static string NoRoom(string target, long missing)
    {
        string drive = Path.GetPathRoot(target).TrimEnd('\\');
        string more = missing > 0 ? " " + (missing / 1048576 + 1) + "MB가 더 필요해요." : "";
        return drive + " 드라이브에 빈 공간이 부족해요." + more + "\n공간을 비운 뒤 다시 실행하세요.";
    }

    static bool IsDiskFull(IOException error)
    {
        int code = error.HResult & 0xFFFF;
        return code == 112 || code == 39;            // ERROR_DISK_FULL, ERROR_HANDLE_DISK_FULL
    }

    static void Unpack(string target, Action<int> tell, bool repair)
    {
        Directory.CreateDirectory(target);
        string inside = Path.GetFullPath(target).TrimEnd('\\') + "\\";
        using (Stream payload = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
        using (var zip = new ZipArchive(payload, ZipArchiveMode.Read))
        {
            long total = 0, written = 0;
            foreach (ZipArchiveEntry entry in zip.Entries) total += entry.Length;
            long missing = MissingRoom(target, total);
            if (missing > 0) throw new NoRoomException { Missing = missing };
            foreach (ZipArchiveEntry entry in zip.Entries)
            {
                string place = Path.GetFullPath(Path.Combine(target, entry.FullName.Replace('/', '\\')));
                if (!place.StartsWith(inside, StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException();
                if (entry.Name.Length == 0) { Directory.CreateDirectory(place); continue; }
                Directory.CreateDirectory(Path.GetDirectoryName(place));
                if (!repair || !IsThere(entry, place)) Again(delegate { WriteFile(entry, place); });      // (the others may be in use)
                written += entry.Length;
                tell(total > 0 ? (int)(written * 100 / total) : 100);
            }
        }
        Again(delegate { File.WriteAllText(Path.Combine(target, Ready), Version, Encoding.UTF8); });
    }

    static void WriteFile(ZipArchiveEntry entry, string place)
    {
        using (Stream from = entry.Open())
        using (var to = new FileStream(place, FileMode.Create, FileAccess.Write, FileShare.Read))
        {
            from.CopyTo(to);
        }
    }

    // Something held by another program is tried again; a full disk is not.
    static void Again(Action work)
    {
        for (int n = 1; ; n++)
        {
            try { work(); return; }
            catch (IOException error)
            {
                if (IsDiskFull(error) || n >= Tries) throw;
            }
            catch (UnauthorizedAccessException)
            {
                if (n >= Tries) throw;
            }
            Thread.Sleep(100 * n);
        }
    }

    // How much is missing for this many bytes (files left from an unfinished
    // unpack are written over); 0 when it fits or cannot be told.
    static long MissingRoom(string target, long total)
    {
        try
        {
            long there = 0;
            foreach (string file in Directory.GetFiles(target, "*", SearchOption.AllDirectories)) there += new FileInfo(file).Length;
            long free = new DriveInfo(Path.GetPathRoot(target)).AvailableFreeSpace;
            return Math.Max(0, total + 16L * 1048576 - there - free);
        }
        catch (Exception) { return 0; }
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
                // Another build may still be unpacking: leave an unfinished folder for an hour.
                if (!name.Contains(".old") && !File.Exists(Path.Combine(folder, Ready))
                    && DateTime.Now - Directory.GetLastWriteTime(folder) < TimeSpan.FromHours(1)) continue;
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
