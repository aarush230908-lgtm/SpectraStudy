using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("SpectraStudy Setup")]
[assembly: AssemblyProduct("SpectraStudy Installer")]
[assembly: AssemblyCompany("SpectraStudy")]
[assembly: AssemblyVersion("1.0.0.0")]

namespace SpectraStudySetup
{
    public class SetupForm : Form
    {
        private readonly string _appVersion;
        private TextBox _pathBox;
        private Button _browseBtn;
        private CheckBox _chkDesktop;
        private CheckBox _chkStartMenu;
        private CheckBox _chkLaunch;
        private TextBox _termsBox;
        private CheckBox _chkAcceptTerms;
        private ProgressBar _progress;
        private Label _statusLbl;
        private Button _installBtn;
        private Button _cancelBtn;
        private bool _installing;

        public SetupForm()
        {
            _appVersion = ReadEmbeddedVersion();
            Text = "SpectraStudy Setup v" + _appVersion;
            StartPosition = FormStartPosition.CenterScreen;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            ClientSize = new Size(540, 560);
            BackColor = Color.FromArgb(244, 251, 246);
            ForeColor = Color.FromArgb(17, 24, 39);
            Font = new Font("Segoe UI", 9.5f, FontStyle.Regular);

            try
            {
                using (Stream icoStream = GetResource("SpectraIcon.ico"))
                {
                    if (icoStream != null) Icon = new Icon(icoStream);
                }
            }
            catch { }

            BuildUi();
        }

        private static Stream GetResource(string name)
        {
            return Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
        }

        private static string ReadEmbeddedVersion()
        {
            try
            {
                using (Stream s = GetResource("SpectraVersion.json"))
                {
                    if (s == null) return "1.0.0";
                    using (var r = new StreamReader(s))
                    {
                        string txt = r.ReadToEnd();
                        Match m = Regex.Match(txt, "\"version\"\\s*:\\s*\"([^\"]+)\"");
                        if (m.Success) return m.Groups[1].Value;
                    }
                }
            }
            catch { }
            return "1.0.0";
        }

        private void BuildUi()
        {
            Panel header = new Panel
            {
                Location = new Point(0, 0),
                Size = new Size(540, 106),
                BackColor = Color.White
            };

            PictureBox logo = new PictureBox
            {
                Location = new Point(22, 16),
                Size = new Size(74, 74),
                SizeMode = PictureBoxSizeMode.Zoom,
                BackColor = Color.Transparent
            };
            try
            {
                using (Stream imgS = GetResource("SpectraLogo.png"))
                {
                    if (imgS != null) logo.Image = Image.FromStream(imgS);
                }
            }
            catch { }
            header.Controls.Add(logo);

            Label title = new Label
            {
                Text = "SpectraStudy",
                Location = new Point(110, 22),
                Size = new Size(380, 32),
                Font = new Font("Segoe UI", 17f, FontStyle.Bold),
                ForeColor = Color.FromArgb(17, 24, 39)
            };
            header.Controls.Add(title);

            Label subtitle = new Label
            {
                Text = "AI Color-Coding PDF Reader for Focused Study  •  v" + _appVersion,
                Location = new Point(112, 56),
                Size = new Size(396, 22),
                Font = new Font("Segoe UI", 9f, FontStyle.Regular),
                ForeColor = Color.FromArgb(71, 85, 105)
            };
            header.Controls.Add(subtitle);

            Panel divider = new Panel
            {
                Location = new Point(0, 105),
                Size = new Size(540, 1),
                BackColor = Color.FromArgb(226, 232, 240)
            };
            header.Controls.Add(divider);
            Controls.Add(header);

            Label pathLbl = new Label
            {
                Text = "Install Location (allows automatic updates without admin prompts):",
                Location = new Point(24, 126),
                Size = new Size(492, 20),
                ForeColor = Color.FromArgb(51, 65, 85)
            };
            Controls.Add(pathLbl);

            string defaultDir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "SpectraStudy"
            );

            _pathBox = new TextBox
            {
                Text = defaultDir,
                Location = new Point(24, 150),
                Size = new Size(402, 26),
                BackColor = Color.White,
                ForeColor = Color.FromArgb(17, 24, 39),
                BorderStyle = BorderStyle.FixedSingle
            };
            Controls.Add(_pathBox);

            _browseBtn = new Button
            {
                Text = "Browse...",
                Location = new Point(434, 149),
                Size = new Size(82, 27),
                FlatStyle = FlatStyle.Flat,
                BackColor = Color.White,
                ForeColor = Color.FromArgb(17, 24, 39),
                Cursor = Cursors.Hand
            };
            _browseBtn.FlatAppearance.BorderColor = Color.FromArgb(203, 213, 225);
            _browseBtn.Click += (s, e) =>
            {
                using (var dlg = new FolderBrowserDialog())
                {
                    dlg.SelectedPath = _pathBox.Text;
                    dlg.Description = "Choose install folder for SpectraStudy";
                    if (dlg.ShowDialog(this) == DialogResult.OK && !string.IsNullOrWhiteSpace(dlg.SelectedPath))
                    {
                        _pathBox.Text = dlg.SelectedPath.TrimEnd('\\');
                        if (!Path.GetFileName(_pathBox.Text).Equals("SpectraStudy", StringComparison.OrdinalIgnoreCase))
                        {
                            _pathBox.Text = Path.Combine(_pathBox.Text, "SpectraStudy");
                        }
                    }
                }
            };
            Controls.Add(_browseBtn);

            _chkDesktop = new CheckBox
            {
                Text = "Create Desktop shortcut",
                Checked = true,
                Location = new Point(24, 192),
                Size = new Size(220, 22),
                ForeColor = Color.FromArgb(30, 41, 59)
            };
            _chkStartMenu = new CheckBox
            {
                Text = "Create Start Menu shortcut",
                Checked = true,
                Location = new Point(255, 192),
                Size = new Size(230, 22),
                ForeColor = Color.FromArgb(30, 41, 59)
            };
            _chkLaunch = new CheckBox
            {
                Text = "Launch SpectraStudy right after installation",
                Checked = true,
                Location = new Point(24, 220),
                Size = new Size(440, 22),
                ForeColor = Color.FromArgb(21, 128, 61)
            };
            Controls.Add(_chkDesktop);
            Controls.Add(_chkStartMenu);
            Controls.Add(_chkLaunch);

            Label termsLbl = new Label
            {
                Text = "Important Terms, AI Providers & Accuracy Notice:",
                Location = new Point(24, 252),
                Size = new Size(492, 18),
                Font = new Font("Segoe UI", 8.8f, FontStyle.Bold),
                ForeColor = Color.FromArgb(17, 24, 39)
            };
            Controls.Add(termsLbl);

            string termsText =
                "1. INDEPENDENT STUDY TOOL: SpectraStudy is an independent study PDF tool and is NOT affiliated with, endorsed by, or sponsored by any exam board or publisher.\r\n\r\n" +
                "2. SINGLE LOCAL API KEY (NO MULTI-KEY STORAGE): AI Auto-Highlight uses your own single API key for whichever provider you choose (Google Gemini, OpenAI, Anthropic Claude, Groq, OpenRouter, or Custom/Local). Only 1 key is stored locally on your computer (plaintext JSON at %USERPROFILE%\\.spectrastudy_config.json) and is never sent to the developer or GitHub.\r\n\r\n" +
                "3. PROVIDER TERMS & AGE REQUIREMENT: By using AI Auto-Highlight, you agree to comply with your chosen AI provider's Terms of Service, usage quotas, and applicable age requirements (typically 18+ or with parental/guardian consent where required). Only the text of the PDF pages you choose is sent directly from your PC to your chosen AI endpoint.\r\n\r\n" +
                "4. AI CAN MAKE MISTAKES (NO GUARANTEE): AI outputs—including highlights, topic labels, PYQ margin badges, formula boxes, flowcharts, and mnemonics—are automated suggestions and CAN BE INACCURATE, INCOMPLETE, OR MISLEADING. Always verify all facts, formulas, and exam years against your official textbook and exam sources. Do not rely solely on AI output for exams.\r\n\r\n" +
                "5. AS-IS / NO WARRANTY & PRIVACY: Software is provided \"AS IS\" without warranty of any kind. Your PDFs, highlights, Text Boxes, themes, and notes stay locally in %USERPROFILE%\\.spectrastudy_library. Only open PDFs you are permitted to use.\r\n\r\n" +
                "6. OPEN-SOURCE ENGINE: Built with permissive open-source libraries (pypdfium2, pypdf, reportlab, Pillow, pywebview, pydantic, google-genai) with zero AGPL dependencies.";

            _termsBox = new TextBox
            {
                Text = termsText,
                Multiline = true,
                ReadOnly = true,
                ScrollBars = ScrollBars.Vertical,
                Location = new Point(24, 274),
                Size = new Size(492, 134),
                BackColor = Color.White,
                ForeColor = Color.FromArgb(51, 65, 85),
                Font = new Font("Segoe UI", 8.2f),
                BorderStyle = BorderStyle.FixedSingle
            };
            Controls.Add(_termsBox);

            _chkAcceptTerms = new CheckBox
            {
                Text = "I understand only 1 API key is stored locally and that AI can make mistakes.",
                Checked = false,
                Location = new Point(24, 416),
                Size = new Size(492, 22),
                Font = new Font("Segoe UI", 8.4f, FontStyle.Bold),
                ForeColor = Color.FromArgb(146, 64, 14)
            };
            _chkAcceptTerms.CheckedChanged += (s, e) =>
            {
                if (!_installing) _installBtn.Enabled = _chkAcceptTerms.Checked;
            };
            Controls.Add(_chkAcceptTerms);

            _statusLbl = new Label
            {
                Text = "Accept the notice above to install SpectraStudy v" + _appVersion + ".",
                Location = new Point(24, 448),
                Size = new Size(492, 20),
                Font = new Font("Segoe UI", 8.8f),
                ForeColor = Color.FromArgb(71, 85, 105)
            };
            Controls.Add(_statusLbl);

            _progress = new ProgressBar
            {
                Location = new Point(24, 474),
                Size = new Size(492, 18),
                Minimum = 0,
                Maximum = 100,
                Value = 0,
                Style = ProgressBarStyle.Continuous
            };
            Controls.Add(_progress);

            _cancelBtn = new Button
            {
                Text = "Close",
                Location = new Point(318, 510),
                Size = new Size(88, 34),
                FlatStyle = FlatStyle.Flat,
                BackColor = Color.White,
                ForeColor = Color.FromArgb(51, 65, 85),
                Cursor = Cursors.Hand
            };
            _cancelBtn.FlatAppearance.BorderColor = Color.FromArgb(203, 213, 225);
            _cancelBtn.Click += (s, e) => { if (!_installing) Close(); };
            Controls.Add(_cancelBtn);

            _installBtn = new Button
            {
                Text = "Install Now",
                Enabled = false,
                Location = new Point(414, 510),
                Size = new Size(102, 34),
                FlatStyle = FlatStyle.Flat,
                BackColor = Color.FromArgb(22, 163, 74),
                ForeColor = Color.White,
                Font = new Font("Segoe UI", 9.5f, FontStyle.Bold),
                Cursor = Cursors.Hand
            };
            _installBtn.FlatAppearance.BorderSize = 0;
            _installBtn.Click += (s, e) => StartInstall();
            Controls.Add(_installBtn);
        }

        private void SetProgress(int pct, string msg)
        {
            if (InvokeRequired)
            {
                BeginInvoke(new Action(() => SetProgress(pct, msg)));
                return;
            }
            _progress.Value = Math.Max(0, Math.Min(100, pct));
            _statusLbl.Text = msg;
        }

        private void StartInstall()
        {
            if (_installing) return;
            string targetDir = _pathBox.Text.Trim();
            if (string.IsNullOrEmpty(targetDir))
            {
                MessageBox.Show(this, "Please select an install directory.", Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }

            _installing = true;
            _installBtn.Enabled = false;
            _browseBtn.Enabled = false;
            _pathBox.Enabled = false;
            _cancelBtn.Enabled = false;

            bool makeDesktop = _chkDesktop.Checked;
            bool makeStartMenu = _chkStartMenu.Checked;
            bool launchAfter = _chkLaunch.Checked;

            new Thread(() =>
            {
                try
                {
                    SetProgress(5, "Preparing install folder...");
                    foreach (Process p in Process.GetProcessesByName("SpectraStudy"))
                    {
                        try { p.Kill(); p.WaitForExit(3000); } catch { }
                    }

                    Directory.CreateDirectory(targetDir);
                    string exePath = Path.Combine(targetDir, "SpectraStudy.exe");
                    string tmpExe = exePath + ".tmp";
                    string icoPath = Path.Combine(targetDir, "spectrastudy_icon.ico");
                    string verPath = Path.Combine(targetDir, "version.json");
                    string uninstallCmd = Path.Combine(targetDir, "Uninstall SpectraStudy.cmd");

                    SetProgress(12, "Extracting SpectraStudy application...");
                    using (Stream gzSrc = GetResource("SpectraPayload.gz"))
                    {
                        if (gzSrc == null) throw new Exception("Embedded installer payload is missing.");
                        long totalSrc = gzSrc.CanSeek ? gzSrc.Length : 1;
                        using (var gz = new GZipStream(gzSrc, CompressionMode.Decompress))
                        using (var outFile = File.Create(tmpExe))
                        {
                            byte[] buf = new byte[131072];
                            int read;
                            int pct = 12;
                            while ((read = gz.Read(buf, 0, buf.Length)) > 0)
                            {
                                outFile.Write(buf, 0, read);
                                if (gzSrc.CanSeek && totalSrc > 0)
                                {
                                    int nextPct = 12 + (int)((gzSrc.Position * 72L) / totalSrc);
                                    if (nextPct > pct)
                                    {
                                        pct = nextPct;
                                        SetProgress(pct, "Installing SpectraStudy v" + _appVersion + "...");
                                    }
                                }
                            }
                        }
                    }

                    SetProgress(86, "Finalizing files...");
                    if (File.Exists(exePath)) File.Delete(exePath);
                    File.Move(tmpExe, exePath);

                    using (Stream icoS = GetResource("SpectraIcon.ico"))
                    using (var f = File.Create(icoPath)) { if (icoS != null) icoS.CopyTo(f); }
                    using (Stream verS = GetResource("SpectraVersion.json"))
                    using (var f = File.Create(verPath)) { if (verS != null) verS.CopyTo(f); }

                    WriteUninstaller(uninstallCmd, targetDir);
                    RegisterUninstallEntry(exePath, icoPath, targetDir, uninstallCmd);

                    SetProgress(92, "Creating shortcuts...");
                    string desktopLnk = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "SpectraStudy.lnk");
                    string startDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.StartMenu), "Programs", "SpectraStudy");
                    if (makeDesktop)
                        CreateShortcut(desktopLnk, exePath, targetDir, icoPath, "SpectraStudy - AI Color-Coding PDF Reader");
                    if (makeStartMenu)
                    {
                        Directory.CreateDirectory(startDir);
                        CreateShortcut(Path.Combine(startDir, "SpectraStudy.lnk"), exePath, targetDir, icoPath, "SpectraStudy - AI Color-Coding PDF Reader");
                        CreateShortcut(Path.Combine(startDir, "Uninstall SpectraStudy.lnk"), uninstallCmd, targetDir, icoPath, "Uninstall SpectraStudy");
                    }

                    SetProgress(100, "Installed SpectraStudy v" + _appVersion + " successfully!");
                    if (launchAfter)
                        Process.Start(new ProcessStartInfo(exePath) { WorkingDirectory = targetDir, UseShellExecute = true });

                    BeginInvoke(new Action(() =>
                    {
                        _installing = false;
                        if (launchAfter) Close();
                        else
                        {
                            _installBtn.Text = "Finish";
                            _cancelBtn.Enabled = true;
                            MessageBox.Show(this, "SpectraStudy v" + _appVersion + " has been installed to:\n" + targetDir, Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
                            Close();
                        }
                    }));
                }
                catch (Exception ex)
                {
                    BeginInvoke(new Action(() =>
                    {
                        _installing = false;
                        _installBtn.Enabled = _chkAcceptTerms.Checked;
                        _browseBtn.Enabled = true;
                        _pathBox.Enabled = true;
                        _cancelBtn.Enabled = true;
                        _statusLbl.Text = "Installation failed: " + ex.Message;
                        MessageBox.Show(this, "Installation error:\n" + ex.Message, Text, MessageBoxButtons.OK, MessageBoxIcon.Error);
                    }));
                }
            })
            { IsBackground = true }.Start();
        }

        private static void CreateShortcut(string lnkPath, string targetPath, string workDir, string iconPath, string desc)
        {
            try
            {
                Type shellType = Type.GetTypeFromProgID("WScript.Shell");
                if (shellType == null) return;
                object shell = Activator.CreateInstance(shellType);
                object sc = shellType.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { lnkPath });
                Type scType = sc.GetType();
                scType.InvokeMember("TargetPath", BindingFlags.SetProperty, null, sc, new object[] { targetPath });
                scType.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, sc, new object[] { workDir });
                scType.InvokeMember("IconLocation", BindingFlags.SetProperty, null, sc, new object[] { iconPath + ",0" });
                scType.InvokeMember("Description", BindingFlags.SetProperty, null, sc, new object[] { desc });
                scType.InvokeMember("Save", BindingFlags.InvokeMethod, null, sc, null);
            }
            catch { }
        }

        private void RegisterUninstallEntry(string exePath, string icoPath, string installDir, string uninstallCmd)
        {
            try
            {
                using (RegistryKey key = Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\Uninstall\SpectraStudy"))
                {
                    if (key == null) return;
                    key.SetValue("DisplayName", "SpectraStudy");
                    key.SetValue("DisplayVersion", _appVersion);
                    key.SetValue("Publisher", "SpectraStudy");
                    key.SetValue("DisplayIcon", icoPath);
                    key.SetValue("InstallLocation", installDir);
                    key.SetValue("UninstallString", "\"" + uninstallCmd + "\"");
                    key.SetValue("NoModify", 1, RegistryValueKind.DWord);
                    key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
                }
            }
            catch { }
        }

        private static void WriteUninstaller(string uninstallCmd, string installDir)
        {
            string desktopLnk = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "SpectraStudy.lnk");
            string startDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.StartMenu), "Programs", "SpectraStudy");
            string psDirEsc = installDir.Replace("'", "''");
            string script = "@echo off\r\n"
                + "title Uninstall SpectraStudy\r\n"
                + "taskkill /F /IM \"SpectraStudy.exe\" >nul 2>&1\r\n"
                + "timeout /t 1 /nobreak >nul\r\n"
                + "del /f /q \"" + desktopLnk + "\" >nul 2>&1\r\n"
                + "rmdir /s /q \"" + startDir + "\" >nul 2>&1\r\n"
                + "reg delete \"HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\SpectraStudy\" /f >nul 2>&1\r\n"
                + "echo SpectraStudy program files removed. Your saved study books remain in %USERPROFILE%\\.spectrastudy_library.\r\n"
                + "cd /d \"%TEMP%\"\r\n"
                + "start \"\" /B powershell -NoProfile -WindowStyle Hidden -Command \"Start-Sleep 2; Remove-Item -LiteralPath '" + psDirEsc + "' -Recurse -Force -ErrorAction SilentlyContinue\"\r\n"
                + "pause\r\n";
            File.WriteAllText(uninstallCmd, script);
        }

        [DllImport("user32.dll")]
        private static extern bool SetProcessDPIAware();

        public static void RunSilentInstall(string targetDir, bool shortcuts)
        {
            Directory.CreateDirectory(targetDir);
            string exePath = Path.Combine(targetDir, "SpectraStudy.exe");
            string tmpExe = exePath + ".tmp";
            string icoPath = Path.Combine(targetDir, "spectrastudy_icon.ico");
            string verPath = Path.Combine(targetDir, "version.json");
            string uninstallCmd = Path.Combine(targetDir, "Uninstall SpectraStudy.cmd");
            using (Stream gzSrc = GetResource("SpectraPayload.gz"))
            {
                if (gzSrc == null) throw new Exception("Embedded installer payload is missing.");
                using (var gz = new GZipStream(gzSrc, CompressionMode.Decompress))
                using (var outFile = File.Create(tmpExe)) { gz.CopyTo(outFile); }
            }
            if (File.Exists(exePath)) File.Delete(exePath);
            File.Move(tmpExe, exePath);
            using (Stream icoS = GetResource("SpectraIcon.ico"))
            using (var f = File.Create(icoPath)) { if (icoS != null) icoS.CopyTo(f); }
            using (Stream verS = GetResource("SpectraVersion.json"))
            using (var f = File.Create(verPath)) { if (verS != null) verS.CopyTo(f); }
            WriteUninstaller(uninstallCmd, targetDir);
            if (shortcuts)
            {
                string desktopLnk = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "SpectraStudy.lnk");
                string startDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.StartMenu), "Programs", "SpectraStudy");
                CreateShortcut(desktopLnk, exePath, targetDir, icoPath, "SpectraStudy - AI Color-Coding PDF Reader");
                Directory.CreateDirectory(startDir);
                CreateShortcut(Path.Combine(startDir, "SpectraStudy.lnk"), exePath, targetDir, icoPath, "SpectraStudy - AI Color-Coding PDF Reader");
            }
        }

        [STAThread]
        public static void Main(string[] args)
        {
            try { SetProcessDPIAware(); } catch { }
            bool silent = false;
            bool noShortcuts = false;
            string silentDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "SpectraStudy");
            foreach (string a in args ?? new string[0])
            {
                if (a.Equals("--silent", StringComparison.OrdinalIgnoreCase) || a.Equals("/S", StringComparison.OrdinalIgnoreCase)) silent = true;
                else if (a.Equals("--no-shortcuts", StringComparison.OrdinalIgnoreCase)) noShortcuts = true;
                else if (a.StartsWith("--dir=", StringComparison.OrdinalIgnoreCase)) silentDir = a.Substring(6).Trim('"');
                else if (a.StartsWith("/D=", StringComparison.OrdinalIgnoreCase)) silentDir = a.Substring(3).Trim('"');
            }
            if (silent) { RunSilentInstall(silentDir, !noShortcuts); return; }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new SetupForm());
        }
    }
}
