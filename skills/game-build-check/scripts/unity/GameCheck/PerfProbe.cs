// PerfProbe - время кадра и память в сборке (навык game-build-check).
// Замер идёт в реальном времени: запуск с -perf <окно>, без -fast и -record, в batchmode БЕЗ -nographics.
// В batchmode все экранные камеры рисуют в RenderTexture размера -res (по умолчанию 2560x1440),
// чтобы цена кадра была ценой нужного разрешения, а не скрытого окна batchmode.
//   PerfProbe.Begin("stress40");   // когда на экране 40 врагов дерутся с героем
//   ... 20-30 с ...
//   PerfProbe.End();               // пишет строку perf в run.jsonl
// Числа: avg_ms, p50_ms, p95_ms, p99_ms, low1_fps (средний fps худшего 1% кадров), max_ms, hitch50 (кадров > 50 мс),
// gpu_avg_ms и cpu_main_avg_ms (FrameTimingManager, нужен PlayerSettings.enableFrameTimingStats), gc_kb_frame.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using Unity.Profiling;
using UnityEngine;
using UnityEngine.Profiling;
using Debug = UnityEngine.Debug;

namespace GameCheck
{
    [DefaultExecutionOrder(-31999)]
    public sealed class PerfProbe : MonoBehaviour
    {
        static PerfProbe inst;
        readonly List<float> ms = new List<float>(8192);
        readonly List<double> gpu = new List<double>(8192), cpu = new List<double>(8192);
        readonly FrameTiming[] ft = new FrameTiming[1];
        long lastTicks;
        string window;
        long gcSum; int gcFrames;
        ProfilerRecorder gcRec, batchRec;
        RenderTexture rt;

        public static bool Running => inst != null && inst.window != null;

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static void Boot()
        {
            if (GameArgs.Perf == null && GameArgs.RecordDir == null && GameArgs.Bot == null && !GameArgs.Smoke) return;
            var go = new GameObject("_PerfProbe");
            DontDestroyOnLoad(go);
            inst = go.AddComponent<PerfProbe>();
        }

        System.Collections.IEnumerator Start()
        {
            // Игрок в batchmode сам ничего не рисует (кадр 0.06 мс - проверено 08.12). Для замера рисуем сами:
            // все камеры по depth в текстуру -res, интерфейс Overlay - на верхнюю камеру, затем чтение 1 точки,
            // чтобы кадр дождался видеокарты. Время кадра = процессор + видеокарта без перекрытия - оценка сверху.
            if (GameArgs.Perf == null || !Application.isBatchMode || GameRecorder.Active
                || SystemInfo.graphicsDeviceType == UnityEngine.Rendering.GraphicsDeviceType.Null) yield break;
            rt = new RenderTexture(GameArgs.ResW, GameArgs.ResH, 24); rt.Create();
            var px = new Texture2D(1, 1, TextureFormat.RGBA32, false);
            var eof = new WaitForEndOfFrame();
            int lastScene = -1;
            while (true)
            {
                yield return eof;
                var cams = new List<Camera>();
                foreach (var c in Camera.allCameras)
                    if (c.enabled && (c.targetTexture == null || c.targetTexture == rt) && c.cullingMask != 0) cams.Add(c);
                if (cams.Count == 0) continue;
                cams.Sort((x, y) => x.depth.CompareTo(y.depth));
                foreach (var c in cams) c.targetTexture = rt;
                int scene = UnityEngine.SceneManagement.SceneManager.GetActiveScene().handle;
                if (scene != lastScene || Time.frameCount % 10 == 0) { GameRecorder.MoveOverlayCanvases(cams[cams.Count - 1]); lastScene = scene; }
                foreach (var c in cams) GameRecorder.RenderCam(c, rt);
                var prev = RenderTexture.active; RenderTexture.active = rt;
                px.ReadPixels(new Rect(0, 0, 1, 1), 0, 0, false);
                RenderTexture.active = prev;
            }
        }

        void OnEnable()
        {
            gcRec = ProfilerRecorder.StartNew(ProfilerCategory.Memory, "GC Allocated In Frame");
            batchRec = ProfilerRecorder.StartNew(ProfilerCategory.Render, "Batches Count");
        }

        void OnDisable() { gcRec.Dispose(); batchRec.Dispose(); }

        public static void Begin(string name)
        {
            if (inst == null) return;
            inst.window = name;
            inst.ms.Clear(); inst.gpu.Clear(); inst.cpu.Clear();
            inst.gcSum = 0; inst.gcFrames = 0;
            inst.lastTicks = 0;
            GameCheckLog.Write("perf_begin", "window", name);
        }

        public static void End()
        {
            if (inst == null || inst.window == null) return;
            inst.Flush();
            inst.window = null;
        }

        void Update()
        {
            if (window == null) return;
            long now = Stopwatch.GetTimestamp();
            if (lastTicks != 0) ms.Add((float)((now - lastTicks) * 1000.0 / Stopwatch.Frequency));
            lastTicks = now;
            FrameTimingManager.CaptureFrameTimings();
            if (FrameTimingManager.GetLatestTimings(1, ft) > 0)
            {
                if (ft[0].gpuFrameTime > 0) gpu.Add(ft[0].gpuFrameTime);
                if (ft[0].cpuMainThreadFrameTime > 0) cpu.Add(ft[0].cpuMainThreadFrameTime);
            }
            if (gcRec.Valid) { gcSum += gcRec.LastValue; gcFrames++; }
        }

        void Flush()
        {
            if (ms.Count < 30) { Debug.LogError($"[GameCheck] perf {window}: мало кадров ({ms.Count})"); return; }
            var s = new List<float>(ms); s.Sort();
            double sum = 0; foreach (var x in s) sum += x;
            int n1 = Math.Max(1, s.Count / 100);
            double worst = 0; for (int i = s.Count - n1; i < s.Count; i++) worst += s[i];
            int hitch = 0; foreach (var x in s) if (x > 50f) hitch++;
            GameCheckLog.Write("perf", "window", window, "frames", s.Count, "res", $"{GameArgs.ResW}x{GameArgs.ResH}",
                "avg_ms", Math.Round(sum / s.Count, 2), "p50_ms", Math.Round(s[s.Count / 2], 2),
                "p95_ms", Math.Round(s[(int)(s.Count * 0.95)], 2), "p99_ms", Math.Round(s[(int)(s.Count * 0.99)], 2),
                "low1_fps", Math.Round(1000.0 / (worst / n1), 1), "max_ms", Math.Round(s[s.Count - 1], 2), "hitch50", hitch,
                "gpu_avg_ms", gpu.Count > 0 ? Math.Round(Avg(gpu), 2) : -1, "cpu_main_avg_ms", cpu.Count > 0 ? Math.Round(Avg(cpu), 2) : -1,
                "gc_kb_frame", gcFrames > 0 ? Math.Round(gcSum / 1024.0 / gcFrames, 2) : -1,
                "batches", batchRec.Valid ? batchRec.LastValue : -1);
            WriteMemory(window);
        }

#if UNITY_STANDALONE_WIN || UNITY_EDITOR_WIN
        [System.Runtime.InteropServices.StructLayout(System.Runtime.InteropServices.LayoutKind.Sequential)]
        struct PMC { public uint cb, PageFaultCount; public UIntPtr PeakWorkingSetSize, WorkingSetSize, QuotaPeakPagedPoolUsage, QuotaPagedPoolUsage,
            QuotaPeakNonPagedPoolUsage, QuotaNonPagedPoolUsage, PagefileUsage, PeakPagefileUsage, PrivateUsage; }
        [System.Runtime.InteropServices.DllImport("psapi.dll")] static extern bool GetProcessMemoryInfo(IntPtr h, out PMC c, uint size);
        [System.Runtime.InteropServices.DllImport("kernel32.dll")] static extern IntPtr GetCurrentProcess();
        // Process.PrivateMemorySize64 в Mono Unity на Windows отдаёт 0 - берём из psapi
        static void ProcessMemory(out long priv, out long ws)
        {
            priv = ws = 0;
            try
            {
                if (GetProcessMemoryInfo(GetCurrentProcess(), out var c, (uint)System.Runtime.InteropServices.Marshal.SizeOf<PMC>()))
                { priv = (long)c.PrivateUsage.ToUInt64(); ws = (long)c.WorkingSetSize.ToUInt64(); }
            }
            catch { }
        }
#else
        static void ProcessMemory(out long priv, out long ws) { priv = ws = 0; }
#endif

        static double Avg(List<double> a) { double s = 0; foreach (var x in a) s += x; return s / a.Count; }

        /// <summary>Снимок памяти: управляемая куча, всё у Unity, видеопамять драйвера (dev), процесс целиком.</summary>
        public static void WriteMemory(string tag)
        {
            long priv = 0, ws = 0;
            ProcessMemory(out priv, out ws);
            const double MB = 1024.0 * 1024.0;
            GameCheckLog.Write("mem", "tag", tag,
                "unity_alloc_mb", Math.Round(Profiler.GetTotalAllocatedMemoryLong() / MB, 1),
                "unity_reserved_mb", Math.Round(Profiler.GetTotalReservedMemoryLong() / MB, 1),
                "mono_used_mb", Math.Round(Profiler.GetMonoUsedSizeLong() / MB, 1),
                "gfx_driver_mb", Math.Round(Profiler.GetAllocatedMemoryForGraphicsDriver() / MB, 1),
                "process_private_mb", Math.Round(priv / MB, 1), "working_set_mb", Math.Round(ws / MB, 1),
                "gc0", GC.CollectionCount(0));
        }
    }
}
