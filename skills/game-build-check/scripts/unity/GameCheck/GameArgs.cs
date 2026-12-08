// GameArgs - один разборщик ключей запуска для всех проверок игры (навык game-build-check).
// Код игры читает только отсюда: GameArgs.Bot, GameArgs.Seed, GameArgs.FeelOn("stop"), GameArgs.VfxOn ...
// Без ключей ничего не меняет: обычный запуск идёт обычным путём.
//
//   -bot <сценарий>        menu | arena | stress | boss | level | full   (бот играет вместо человека)
//   -seed N                одно зерно для UnityEngine.Random и System.Random игры
//   -feel on|off|nostop,noshake   тумблеры отклика удара (game-combat)
//   -vfx on|off            тумблер эффектов (game-vfx): слой VFX убирается из камер, свет эффектов гаснет
//   -record <папка>        запись 60 к/с в mp4 (GameRecorder), размер кадра из -res
//   -res WxH               размер кадра записи и замера (RenderTexture), по умолчанию 2560x1440
//   -fast                  шаг игры ровно 1/60 (Time.captureDeltaTime), кадры без ограничения
//   -perf <окно>           замер времени кадра в реальном времени (без -fast, без -record)
//   -smoke                 обычный путь запуска + бот проходит меню (без демо-веток)
//   -seconds N             предел игрового времени прогона (по умолчанию 120)
//   -out <папка>           куда писать run.jsonl и отчёты
//   -dodge on|off          бот уклоняется (game-combat: dodge / nododge)
//   -nosound -nomusic      тишина (в любом проверочном режиме звук выключен и без них)
//   -hostlocal             сетевой хост только на 127.0.0.1 (окно брандмауэра Windows не всплывает)
// Старые записи из game-combat понимаются: "-scenario packs -bot dodge" = "-bot arena -dodge on".
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace GameCheck
{
    public static class GameArgs
    {
        public static string Bot;                 // null - играет человек
        public static bool Dodge = true;
        public static int Seed = -1;              // -1 - случайное
        public static string Feel = "on";         // on | off | nostop,noshake,...
        public static bool VfxOn = true;
        public static string RecordDir;
        public static int ResW = 2560, ResH = 1440;
        public static bool ResGiven;
        public static bool Fast;
        public static string Perf;                // имя окна замера, например stress40
        public static bool Smoke;
        public static float Seconds = 120f;
        public static string Out;
        public static bool NoSound, NoMusic, HostLocal;
        public static readonly List<string> Unknown = new List<string>();

        /// <summary>Любой проверочный режим: бот, запись, замер, smoke.</summary>
        public static bool IsCheck => Bot != null || RecordDir != null || Perf != null || Smoke;
        public static bool Silent => NoSound || IsCheck || Application.isBatchMode;

        public static readonly string[] Scenarios = { "menu", "arena", "stress", "boss", "level", "full" };
        static readonly Dictionary<string, string> Alias = new Dictionary<string, string>
        {
            { "packs", "arena" }, { "combat", "arena" }, { "40", "stress" }, { "walk", "level" }, { "all", "full" },
        };

        static bool parsed;

        static GameArgs() { Parse(Environment.GetCommandLineArgs()); }

        public static void Parse(string[] a)
        {
            parsed = true;
            string scenario = null, botWord = null;
            for (int i = 1; i < a.Length; i++)
            {
                string k = a[i].ToLowerInvariant();
                string v = i + 1 < a.Length && !a[i + 1].StartsWith("-") ? a[i + 1] : null;
                bool used = true;
                switch (k)
                {
                    case "-bot": botWord = v?.ToLowerInvariant(); break;
                    case "-scenario": scenario = v?.ToLowerInvariant(); break;
                    case "-dodge": Dodge = v == null || On(v); break;
                    case "-seed": if (v != null) Seed = int.Parse(v, CultureInfo.InvariantCulture); break;
                    case "-feel": Feel = (v ?? "on").ToLowerInvariant(); break;
                    case "-vfx": VfxOn = v == null || On(v); break;
                    case "-record": RecordDir = v; break;
                    case "-res":
                        if (v != null)
                        {
                            var p = v.ToLowerInvariant().Split('x');
                            ResW = int.Parse(p[0], CultureInfo.InvariantCulture);
                            ResH = int.Parse(p[1], CultureInfo.InvariantCulture);
                            ResGiven = true;
                        }
                        break;
                    case "-fast": Fast = true; v = null; break;
                    case "-perf": Perf = v ?? "perf"; break;
                    case "-smoke": Smoke = true; v = null; break;
                    case "-seconds": if (v != null) Seconds = float.Parse(v, CultureInfo.InvariantCulture); break;
                    case "-out": Out = v; break;
                    case "-nosound": NoSound = true; v = null; break;
                    case "-nomusic": NoMusic = true; v = null; break;
                    case "-hostlocal": HostLocal = true; v = null; break;
                    default: used = false; break;
                }
                if (used && v != null) i++;
            }
            // старые ключи game-combat: -bot dodge|nododge - это режим уклонения, сценарий - в -scenario
            if (botWord == "dodge" || botWord == "nododge") { Dodge = botWord == "dodge"; botWord = null; }
            string s = botWord ?? scenario;
            if (s != null && Alias.TryGetValue(s, out var real)) s = real;
            if (s != null && Array.IndexOf(Scenarios, s) < 0)
                Debug.LogError($"[GameArgs] неизвестный сценарий '{s}', есть: {string.Join(", ", Scenarios)}");
            Bot = s;
            // по умолчанию - папка checks рядом с exe (в редакторе - рядом с Assets), не AppData автора
            if (Out == null && IsCheck)
                Out = RecordDir ?? System.IO.Path.Combine(System.IO.Path.GetDirectoryName(Application.dataPath), "checks");
        }

        static bool On(string v) => v != "off" && v != "0" && v != "false" && v != "no";

        /// <summary>Слой отклика включён? Имена слоёв: stop, shake, knock, flash, numbers, sound, aim.</summary>
        public static bool FeelOn(string layer)
        {
            if (Feel == "off") return false;
            if (Feel == "on") return true;
            return Feel.IndexOf("no" + layer, StringComparison.Ordinal) < 0;
        }

        /// <summary>Строка ключей для первой строки лога (meta) - по ней проверяют, что запуск был тем, что заявлен.</summary>
        public static string Describe()
        {
            var b = new StringBuilder();
            b.Append("bot=").Append(Bot ?? "-").Append(" seed=").Append(Seed).Append(" feel=").Append(Feel)
             .Append(" vfx=").Append(VfxOn ? "on" : "off").Append(" fast=").Append(Fast ? 1 : 0)
             .Append(" res=").Append(ResW).Append('x').Append(ResH)
             .Append(" record=").Append(RecordDir != null ? 1 : 0).Append(" perf=").Append(Perf ?? "-")
             .Append(" smoke=").Append(Smoke ? 1 : 0).Append(" dodge=").Append(Dodge ? 1 : 0);
            return b.ToString();
        }

        /// <summary>Зерно для System.Random игры: одно на прогон.</summary>
        public static System.Random NewRandom(int salt = 0) =>
            new System.Random(Seed >= 0 ? Seed * 7919 + salt : Environment.TickCount + salt);

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
        static void Apply()
        {
            if (!parsed) Parse(Environment.GetCommandLineArgs());
            if (Seed >= 0) UnityEngine.Random.InitState(Seed);
            if (Silent) { AudioListener.volume = 0f; AudioListener.pause = true; }
            if (Fast || RecordDir != null)
            {
                // ускорение верным шагом: каждый кадр = ровно 1/60 с игры, кадры так быстро, как тянет машина
                QualitySettings.vSyncCount = 0;
                Application.targetFrameRate = -1;
                Time.captureDeltaTime = 1f / 60f;
            }
            if (Perf != null)
            {
                if (Fast || RecordDir != null) Debug.LogError("[GameArgs] -perf нельзя вместе с -fast или -record: замер идёт в реальном времени");
                QualitySettings.vSyncCount = 0;
                Application.targetFrameRate = -1;
            }
            if (IsCheck) Application.runInBackground = true;
            if (!VfxOn) SceneManager.sceneLoaded += (s, m) => ApplyVfxOff();
            if (IsCheck) GameCheckLog.Init();
        }

        /// <summary>-vfx off: слой VFX убрать из всех камер, свет на слое VFX погасить.
        /// Эффекты, которые рождаются позже из пула, сами смотрят GameArgs.VfxOn (свет и декали).</summary>
        public static void ApplyVfxOff()
        {
            int vfx = LayerMask.NameToLayer("VFX");
            if (vfx < 0) { Debug.LogError("[GameArgs] -vfx off: в проекте нет слоя VFX"); return; }
            foreach (var c in Camera.allCameras) c.cullingMask &= ~(1 << vfx);
            foreach (var l in UnityEngine.Object.FindObjectsByType<Light>(FindObjectsSortMode.None))
                if (l.gameObject.layer == vfx) l.enabled = false;
        }
    }
}
