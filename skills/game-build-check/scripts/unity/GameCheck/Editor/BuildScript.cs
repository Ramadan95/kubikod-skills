// BuildScript - сборка Windows из командной строки (навык game-build-check).
//   Unity.exe -batchmode -nographics -quit -projectPath <проект> -executeMethod GameCheck.EditorTools.BuildScript.Dev -logFile <лог>
//   Unity.exe -batchmode -nographics -quit -projectPath <проект> -executeMethod GameCheck.EditorTools.BuildScript.Release -buildVersion 0.3.0 -logFile <лог>
// Ключи: -buildOut <папка> (иначе <проект>/../Builds/dev или /Builds/release/<версия>), -buildVersion X.Y.Z (только Release).
// Сцены - включённые в Build Settings, первая - стартовая (меню). Код выхода: 0 - собрано, 1 - нет.
// Рядом с exe пишет build_info.json, в <Builds>/builds.jsonl добавляет строку журнала.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using UnityEditor;
using UnityEditor.Build.Reporting;
using UnityEngine;
using Debug = UnityEngine.Debug;

namespace GameCheck.EditorTools
{
    public static class BuildScript
    {
        public static void Dev() => Run(dev: true);
        public static void Release() => Run(dev: false);

        static void Run(bool dev)
        {
            int code = 1;
            try { code = Build(dev) ? 0 : 1; }
            catch (Exception e) { Debug.LogError("[Build] " + e); }
            if (Application.isBatchMode) EditorApplication.Exit(code);
        }

        static bool Build(bool dev)
        {
            string project = Path.GetDirectoryName(Application.dataPath);
            string buildsRoot = Path.GetFullPath(Path.Combine(project, "..", "Builds"));
            string version = Arg("-buildVersion", null);
            if (!dev && version != null) PlayerSettings.bundleVersion = version;
            version = PlayerSettings.bundleVersion;
            string outDir = Arg("-buildOut", dev ? Path.Combine(buildsRoot, "dev") : Path.Combine(buildsRoot, "release", version));
            string product = Safe(PlayerSettings.productName);
            string exe = Path.Combine(outDir, product + ".exe");

            var scenes = EditorBuildSettings.scenes.Where(s => s.enabled && File.Exists(s.path)).Select(s => s.path).ToArray();
            if (scenes.Length == 0) { Debug.LogError("[Build] в Build Settings нет включённых сцен"); return false; }

            // договорённости проверок: замер GPU, игра не встаёт без фокуса, лог игрока включён, обычный запуск - на весь экран
            Set("enableFrameTimingStats", PlayerSettings.enableFrameTimingStats, true, v => PlayerSettings.enableFrameTimingStats = v);
            Set("runInBackground", PlayerSettings.runInBackground, true, v => PlayerSettings.runInBackground = v);
            Set("usePlayerLog", PlayerSettings.usePlayerLog, true, v => PlayerSettings.usePlayerLog = v);
            Set("defaultIsNativeResolution", PlayerSettings.defaultIsNativeResolution, true, v => PlayerSettings.defaultIsNativeResolution = v);
            if (PlayerSettings.fullScreenMode != FullScreenMode.FullScreenWindow)
            {
                Debug.Log($"[Build] fullScreenMode {PlayerSettings.fullScreenMode} -> FullScreenWindow");
                PlayerSettings.fullScreenMode = FullScreenMode.FullScreenWindow;
            }

            if (dev && Directory.Exists(outDir)) Directory.Delete(outDir, true);   // dev - всегда одна, свежая
            Directory.CreateDirectory(outDir);
            var opts = new BuildPlayerOptions
            {
                scenes = scenes,
                locationPathName = exe,
                target = BuildTarget.StandaloneWindows64,
                targetGroup = BuildTargetGroup.Standalone,
                options = dev ? BuildOptions.Development : BuildOptions.None,
            };
            var sw = Stopwatch.StartNew();
            BuildReport report = BuildPipeline.BuildPlayer(opts);
            var sum = report.summary;
            bool ok = sum.result == BuildResult.Succeeded;
            Debug.Log($"[Build] result {sum.result} kind {(dev ? "dev" : "release")} version {version} size {sum.totalSize / (1024 * 1024)} MB " +
                      $"time {sw.Elapsed.TotalSeconds:F0} s errors {sum.totalErrors} warnings {sum.totalWarnings} exe {exe}");

            string info = Info(dev, version, exe, scenes, report, sw.Elapsed.TotalSeconds, project);
            if (ok) File.WriteAllText(Path.Combine(outDir, "build_info.json"), info, new UTF8Encoding(false));
            Directory.CreateDirectory(buildsRoot);
            File.AppendAllText(Path.Combine(buildsRoot, "builds.jsonl"), info.Replace("\n", " ") + "\n", new UTF8Encoding(false));
            return ok;
        }

        static string Info(bool dev, string version, string exe, string[] scenes, BuildReport r, double secs, string project)
        {
            var s = r.summary;
            var top = new List<KeyValuePair<string, ulong>>();
            try
            {
                top = r.packedAssets.SelectMany(p => p.contents)
                    .GroupBy(c => c.sourceAssetPath).Select(g => new KeyValuePair<string, ulong>(g.Key, (ulong)g.Sum(c => (long)c.packedSize)))
                    .OrderByDescending(kv => kv.Value).Take(15).ToList();
            }
            catch { }
            var b = new StringBuilder("{\n");
            void P(string k, object v, bool last = false)
            {
                string val = v is string str ? "\"" + str.Replace("\\", "/").Replace("\"", "'") + "\"" : Convert.ToString(v, CultureInfo.InvariantCulture).ToLowerInvariant();
                b.Append("  \"").Append(k).Append("\": ").Append(val).Append(last ? "\n" : ",\n");
            }
            P("time", DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss"));
            P("kind", dev ? "dev" : "release");
            P("version", version);
            P("result", s.result.ToString());
            P("exe", exe);
            P("unity", Application.unityVersion);
            P("git", Git(project, "rev-parse --short HEAD"));
            P("git_dirty_files", Git(project, "status --porcelain").Split('\n').Count(l => l.Trim().Length > 0));
            P("seconds", Math.Round(secs));
            P("size_mb", Math.Round(s.totalSize / 1048576.0, 1));
            P("errors", s.totalErrors);
            P("warnings", s.totalWarnings);
            P("scenes", string.Join(";", scenes));
            b.Append("  \"top_assets_mb\": {");
            b.Append(string.Join(", ", top.Select(kv => $"\"{kv.Key.Replace("\\", "/")}\": {(kv.Value / 1048576.0).ToString("F2", CultureInfo.InvariantCulture)}")));
            b.Append("}\n}");
            return b.ToString();
        }

        static void Set(string name, bool cur, bool want, Action<bool> set)
        {
            if (cur == want) return;
            Debug.Log($"[Build] {name} {cur} -> {want}");
            set(want);
        }

        static string Git(string dir, string args)
        {
            try
            {
                var p = Process.Start(new ProcessStartInfo("git", args)
                { WorkingDirectory = dir, RedirectStandardOutput = true, UseShellExecute = false, CreateNoWindow = true });
                string o = p.StandardOutput.ReadToEnd().Trim();
                p.WaitForExit(10000);
                return p.ExitCode == 0 ? o : "";
            }
            catch { return ""; }
        }

        static string Arg(string name, string def)
        {
            var a = Environment.GetCommandLineArgs();
            for (int i = 0; i < a.Length - 1; i++) if (a[i] == name) return a[i + 1];
            return def;
        }

        static string Safe(string s)
        {
            foreach (char c in Path.GetInvalidFileNameChars()) s = s.Replace(c, '_');
            return string.IsNullOrWhiteSpace(s) ? "Game" : s;
        }
    }
}
