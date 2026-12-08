// GameRecorder - запись игры без окна (навык game-build-check).
// Проверен на трёх играх, 2560x1440 60 к/с.
// Запуск сборки: Game.exe -batchmode -nosound -record <папка> [-res 2560x1440] [-record-skip S] [-record-still N]
//                [-seconds N] [-ffmpeg путь] -logFile <лог>          (БЕЗ -nographics - иначе кадры чёрные)
// Игровое время идёт ровно 1/60 на кадр (Time.captureDeltaTime), поэтому видео плавное при любой скорости машины:
// кадр видео = кадр игры. Все включённые камеры рисуются по depth в одну RenderTexture, холсты Overlay
// переводятся на верхнюю камеру, чтобы интерфейс попал в кадр. Кадры идут в ffmpeg по трубе (H.264 crf 15).
// Выход: capture.mp4, frames.csv (кадр, игровое время, реальные мс кадра), still_<сек>.png, строки [Record] в логе.
// Конец записи: GameCheckLog.End(...) сценария, -seconds игрового времени или выход из игры.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using UnityEngine;
using UnityEngine.Rendering;
using Debug = UnityEngine.Debug;

namespace GameCheck
{
    public sealed class GameRecorder : MonoBehaviour
    {
        const string KnownFfmpeg = @"C:\ffmpeg\bin\ffmpeg.exe";
        string dir, ffmpeg;
        float skip, stillEvery = 10f;
        int width, height;
        const int Fps = 60;
        Process ff; Stream ffin;
        readonly StringBuilder csv = new StringBuilder("frame,t,real_ms\n");
        long written;
        int lastScene = -1;

        public static bool Active { get; private set; }
        /// <summary>Номер кадра записи (как в frames.csv) - писать в лог боя полем frame, чтобы найти кадр в видео.</summary>
        public static long Frame { get; private set; }

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static void Boot()
        {
            if (GameArgs.RecordDir == null) return;
            if (SystemInfo.graphicsDeviceType == GraphicsDeviceType.Null)
            {
                Debug.LogError("[Record] запуск с -nographics: кадров нет. Запись - только batchmode без -nographics");
                return;
            }
            var go = new GameObject("_GameRecorder");
            DontDestroyOnLoad(go);
            var r = go.AddComponent<GameRecorder>();
            r.dir = GameArgs.RecordDir;
            r.width = GameArgs.ResW; r.height = GameArgs.ResH;
            var a = Environment.GetCommandLineArgs();
            for (int i = 1; i + 1 < a.Length; i++)
            {
                string k = a[i].ToLowerInvariant(), v = a[i + 1];
                if (k == "-record-skip") r.skip = float.Parse(v, CultureInfo.InvariantCulture);
                else if (k == "-record-still") r.stillEvery = float.Parse(v, CultureInfo.InvariantCulture);
                else if (k == "-ffmpeg") r.ffmpeg = v;
            }
            r.ffmpeg ??= Environment.GetEnvironmentVariable("FFMPEG") ?? (File.Exists(KnownFfmpeg) ? KnownFfmpeg : "ffmpeg");
            Active = true;
            r.StartCoroutine(r.Loop());
        }

        IEnumerator Loop()
        {
            Directory.CreateDirectory(dir);
            var rt = new RenderTexture(width, height, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
            rt.Create();
            var tex = new Texture2D(width, height, TextureFormat.RGB24, false, false);
            var buf = new byte[width * height * 3];
            string mp4 = Path.Combine(dir, "capture.mp4");
            long skipFrames = (long)(skip * Fps), frame = 0;
            var wall = Stopwatch.StartNew();
            long lastTicks = Stopwatch.GetTimestamp();
            Debug.Log($"[Record] start {width}x{height} {Fps} fps skip={skip}s dir={dir} pipeline={(GraphicsSettings.currentRenderPipeline ? GraphicsSettings.currentRenderPipeline.name : "builtin")} gfx={SystemInfo.graphicsDeviceType}");
            var end = new WaitForEndOfFrame();
            while (!GameCheckLog.Ended)
            {
                yield return end;
                Time.captureDeltaTime = 1f / Fps;   // игра могла сбросить - держим
                QualitySettings.vSyncCount = 0;
                Application.targetFrameRate = -1;
                frame++;
                if (frame <= skipFrames) continue;

                var cams = new List<Camera>();
                foreach (var c in Camera.allCameras)
                    if (c.enabled && (c.targetTexture == null || c.targetTexture == rt) && c.cullingMask != 0) cams.Add(c);
                cams.Sort((x, y) => x.depth.CompareTo(y.depth));
                if (cams.Count == 0) continue;
                // текстура насовсем: CanvasScaler раскладывает интерфейс по размеру цели камеры, а не скрытого окна batchmode
                foreach (var c in cams) if (c.targetTexture != rt) c.targetTexture = rt;
                // холсты Overlay новой сцены переводим сразу, иначе первые кадры после загрузки идут без интерфейса
                int scene = UnityEngine.SceneManagement.SceneManager.GetActiveScene().handle;
                if (scene != lastScene || (frame - skipFrames) % 10 == 1) { MoveOverlayCanvases(cams[cams.Count - 1]); lastScene = scene; }
                Canvas.ForceUpdateCanvases();
                foreach (var cam in cams) RenderCam(cam, rt);

                if (ff == null && !StartFfmpeg(mp4)) yield break;

                var prev = RenderTexture.active;
                RenderTexture.active = rt;
                tex.ReadPixels(new Rect(0, 0, width, height), 0, 0, false);
                RenderTexture.active = prev;
                tex.GetRawTextureData<byte>().CopyTo(buf);
                long n = frame - skipFrames;
                Frame = n;
                if (n == 30) Debug.Log($"[Record] frame 30 mean brightness {Brightness(buf):F1}/255 cams={cams.Count} ({string.Join(",", cams.ConvertAll(c => c.name))})");
                if (stillEvery > 0 && (n == 5 || n % (long)(stillEvery * Fps) == 0))
                    File.WriteAllBytes(Path.Combine(dir, string.Format(CultureInfo.InvariantCulture, "still_{0:000.0}.png", n / (float)Fps)), tex.EncodeToPNG());
                try { ffin.Write(buf, 0, buf.Length); written++; }
                catch (Exception e) { Debug.LogError("[Record] труба ffmpeg оборвалась: " + e.Message); break; }
                long now = Stopwatch.GetTimestamp();
                csv.Append(n).Append(',').Append(Time.timeAsDouble.ToString("F4", CultureInfo.InvariantCulture)).Append(',')
                   .Append(((now - lastTicks) * 1000.0 / Stopwatch.Frequency).ToString("F2", CultureInfo.InvariantCulture)).Append('\n');
                lastTicks = now;
                if (written % 600 == 0) Debug.Log($"[Record] {written} кадров ({written / (float)Fps:F0} с игры), реально {wall.Elapsed.TotalSeconds:F0} с");
            }
            Finish();
        }

        bool StartFfmpeg(string mp4)
        {
            try
            {
                ff = Process.Start(new ProcessStartInfo
                {
                    FileName = ffmpeg,
                    Arguments = $"-y -loglevel error -f rawvideo -pix_fmt rgb24 -s {width}x{height} -r {Fps} -i - -vf vflip -an " +
                                $"-c:v libx264 -preset veryfast -crf 15 -pix_fmt yuv420p -movflags +faststart \"{mp4}\"",
                    UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true, RedirectStandardError = true,
                });
                ff.ErrorDataReceived += (s, e) => { if (!string.IsNullOrEmpty(e.Data)) Debug.Log("[ffmpeg] " + e.Data); };
                ff.BeginErrorReadLine();
                try { ff.PriorityClass = ProcessPriorityClass.BelowNormal; } catch { }
                ffin = ff.StandardInput.BaseStream;
                return true;
            }
            catch (Exception e) { Debug.LogError($"[Record] ffmpeg не запустился ({ffmpeg}): {e.Message}"); return false; }
        }

        void Finish()
        {
            if (ff == null) return;
            try { ffin?.Flush(); ffin?.Close(); ff.WaitForExit(180000); } catch (Exception e) { Debug.LogError("[Record] " + e.Message); }
            try { File.WriteAllText(Path.Combine(dir, "frames.csv"), csv.ToString()); } catch { }
            Debug.Log($"[Record] done frames={written} mp4={Path.Combine(dir, "capture.mp4")}");
            ff = null; Active = false;
        }

        void OnApplicationQuit() => Finish();   // End() сценария закрывает игру - дописать файл до выхода

        static float Brightness(byte[] b)
        {
            long sum = 0; int cnt = 0;
            for (int i = 0; i + 2 < b.Length; i += 3 * 997) { sum += b[i] + b[i + 1] + b[i + 2]; cnt += 3; }
            return sum / (float)Math.Max(1, cnt);
        }

        internal static void RenderCam(Camera cam, RenderTexture rt)
        {
            if (GraphicsSettings.currentRenderPipeline != null)
            {
                var req = new RenderPipeline.StandardRequest { destination = rt };
                if (RenderPipeline.SupportsRenderRequest(cam, req)) { RenderPipeline.SubmitRenderRequest(cam, req); return; }
            }
            cam.targetTexture = rt;
            cam.Render();
        }

        internal static void MoveOverlayCanvases(Camera uiCam)
        {
            foreach (var cv in FindObjectsByType<Canvas>(FindObjectsSortMode.None))
            {
                if (!cv.isRootCanvas) continue;
                if (cv.renderMode == RenderMode.ScreenSpaceOverlay || (cv.renderMode == RenderMode.ScreenSpaceCamera && cv.worldCamera == null))
                {
                    cv.renderMode = RenderMode.ScreenSpaceCamera;
                    cv.worldCamera = uiCam;
                    cv.planeDistance = uiCam.nearClipPlane + 0.1f;
                }
            }
        }
    }
}
