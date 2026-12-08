// GameCheckLog - журнал проверочного прогона <-out>/run.jsonl (навык game-build-check).
// Одна строка - одно событие, "t" - игровое время, "real" - секунды от старта процесса.
//   meta  - ключи запуска, версия, сборка, железо (первая строка)
//   stage - этап пути игрока: boot, menu, level_loaded, fight, boss, death, victory, menu_again, quit ...
//   error - любое Error/Exception/Assert из лога Unity (это FAIL прогона)
//   beat  - пульс раз в 5 с игрового времени (внешний запуск видит, что игра идёт)
//   perf, mem - замеры PerfProbe
//   end   - итог: result pass|fail|timeout|quit_without_end, errors, max_dt_ms, frames
// Код выхода процесса: 0 - pass, 1 - fail или ошибки в логе, 3 - вышло время (-seconds).
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using UnityEngine;
using UnityEngine.SceneManagement;
using Debug = UnityEngine.Debug;

namespace GameCheck
{
    [DefaultExecutionOrder(-32000)]
    public sealed class GameCheckLog : MonoBehaviour
    {
        static GameCheckLog inst;
        static StreamWriter w;
        static readonly object gate = new object();
        static int errors;
        static bool ended;
        static double startOffset;      // секунд от старта процесса до первого кадра движка
        static readonly HashSet<string> stages = new HashSet<string>();
        float nextBeat = 5f;
        float maxDt;
        long frames;

        public static int Errors => errors;
        public static bool Ended => ended;
        public static string Dir { get; private set; }

        internal static void Init()
        {
            if (inst != null) return;
            Dir = GameArgs.Out;
            Directory.CreateDirectory(Dir);
            w = new StreamWriter(Path.Combine(Dir, "run.jsonl"), false, new UTF8Encoding(false)) { AutoFlush = true };
            try { startOffset = (DateTime.Now - Process.GetCurrentProcess().StartTime).TotalSeconds - Time.realtimeSinceStartupAsDouble; }
            catch { startOffset = 0; }
            Application.logMessageReceivedThreaded += OnLog;
            var go = new GameObject("_GameCheckLog");
            DontDestroyOnLoad(go);
            inst = go.AddComponent<GameCheckLog>();
            Write("meta", "args", GameArgs.Describe(), "version", Application.version, "unity", Application.unityVersion,
                  "build", Debug.isDebugBuild ? "dev" : "release", "batch", Application.isBatchMode,
                  "gpu", SystemInfo.graphicsDeviceName, "gfx", SystemInfo.graphicsDeviceType.ToString(),
                  "cpu", SystemInfo.processorType, "ram_mb", SystemInfo.systemMemorySize,
                  "cmd", string.Join(" ", Environment.GetCommandLineArgs(), 1, Environment.GetCommandLineArgs().Length - 1));
            Stage("boot");
            SceneManager.sceneLoaded += (s, m) => Write("scene", "name", s.name, "mode", m.ToString());
        }

        /// <summary>Секунды от старта процесса (вместе с заставкой Unity) - для времени загрузки.</summary>
        public static double Real => Time.realtimeSinceStartupAsDouble + startOffset;

        /// <summary>Этап пути игрока. Повтор того же этапа пишется с номером (menu, menu#2).</summary>
        public static void Stage(string name)
        {
            string n = name; int k = 2;
            while (!stages.Add(n)) n = name + "#" + k++;
            Write("stage", "name", n);
            PerfProbe.WriteMemory(n);   // память на каждом этапе: пик и утечка «меню -> меню#2»
            Debug.Log($"[GameCheck] stage {n} t={Time.timeAsDouble:F2} real={Real:F2}");
        }

        public static bool Reached(string name) => stages.Contains(name);

        static bool expectQuit;
        /// <summary>Бот сейчас нажмёт «Выход»: штатный Application.Quit игры считается успешным концом прогона.</summary>
        public static void ExpectQuit() => expectQuit = true;

        /// <summary>Своё событие: GameCheckLog.Event("kill", "id", 12, "role", "swarm").</summary>
        public static void Event(string ev, params object[] kv) => Write(ev, kv);

        /// <summary>Конец прогона: пишет итог и закрывает игру с кодом.</summary>
        public static void End(string result, string reason = null)
        {
            if (ended) return;
            ended = true;
            if (result == "pass" && errors > 0) { reason = $"{errors} ошибок в логе"; result = "fail"; }
            PerfProbe.WriteMemory("end");
            Write("end", "result", result, "reason", reason ?? "", "errors", errors,
                  "max_dt_ms", Math.Round((inst ? inst.maxDt : 0) * 1000f, 2), "frames", inst ? inst.frames : 0);
            Debug.Log($"[GameCheck] END {result} {reason} errors={errors}");
            int code = result == "pass" ? 0 : result == "timeout" ? 3 : 1;
            lock (gate) { w?.Flush(); }
            Application.Quit(code);
        }

        void Update()
        {
            frames++;
            if (Time.frameCount > 2) maxDt = Mathf.Max(maxDt, Time.deltaTime);
            if (Time.time >= nextBeat)
            {
                nextBeat += 5f;
                Write("beat", "fps_real", Math.Round(1.0 / Math.Max(1e-6, Time.unscaledDeltaTime), 1), "scene", SceneManager.GetActiveScene().name);
            }
            if (!ended && Time.time > GameArgs.Seconds) End("timeout", $"прошло {GameArgs.Seconds} с игрового времени");
        }

        void OnApplicationQuit()
        {
            if (!ended)
            {
                ended = true;
                string res = expectQuit ? (errors == 0 ? "pass" : "fail") : "quit_without_end";
                Stage("quit");
                PerfProbe.WriteMemory("end");
                Write("end", "result", res, "reason", expectQuit ? "штатный выход из меню" : "игра закрылась сама", "errors", errors,
                      "max_dt_ms", Math.Round(maxDt * 1000f, 2), "frames", frames);
            }
            Application.logMessageReceivedThreaded -= OnLog;
            lock (gate) { w?.Flush(); w?.Dispose(); w = null; }
        }

        static void OnLog(string msg, string stack, LogType type)
        {
            if (type != LogType.Error && type != LogType.Exception && type != LogType.Assert) return;
            if (msg.StartsWith("[GameCheck]")) return;
            System.Threading.Interlocked.Increment(ref errors);
            string first = stack?.Split('\n')[0] ?? "";
            Write("error", "type", type.ToString(), "msg", msg.Length > 400 ? msg.Substring(0, 400) : msg, "at", first);
        }

        internal static void Write(string ev, params object[] kv)
        {
            var b = new StringBuilder(128);
            b.Append("{\"ev\":\"").Append(ev).Append('"');
            double t = 0, real = 0;
            try { t = Time.timeAsDouble; real = Real; } catch { /* не главный поток */ }
            b.Append(",\"t\":").Append(t.ToString("F3", CultureInfo.InvariantCulture));
            b.Append(",\"real\":").Append(real.ToString("F3", CultureInfo.InvariantCulture));
            for (int i = 0; i + 1 < kv.Length; i += 2)
            {
                b.Append(",\"").Append(kv[i]).Append("\":");
                Val(b, kv[i + 1]);
            }
            b.Append('}');
            lock (gate) { w?.WriteLine(b.ToString()); }
        }

        static void Val(StringBuilder b, object v)
        {
            switch (v)
            {
                case null: b.Append("null"); break;
                case bool x: b.Append(x ? "true" : "false"); break;
                case int _: case long _: b.Append(Convert.ToString(v, CultureInfo.InvariantCulture)); break;
                case float f: b.Append(float.IsFinite(f) ? f.ToString("R", CultureInfo.InvariantCulture) : "null"); break;
                case double d: b.Append(double.IsFinite(d) ? d.ToString("R", CultureInfo.InvariantCulture) : "null"); break;
                default:
                    b.Append('"');
                    foreach (char c in v.ToString())
                    {
                        if (c == '"' || c == '\\') b.Append('\\').Append(c);
                        else if (c == '\n') b.Append("\\n");
                        else if (c == '\r') { }
                        else if (c == '\t') b.Append("\\t");
                        else if (c < ' ') b.Append(' ');
                        else b.Append(c);
                    }
                    b.Append('"');
                    break;
            }
        }
    }
}
