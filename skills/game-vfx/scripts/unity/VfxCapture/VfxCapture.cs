// VfxCapture - съёмка эффектов для самопроверки без окна (batchmode, PlayMode-тест или dev-сборка).
// Каждый кадр снимает три картинки с игровой камеры:
//   on/    - как в игре;
//   off/   - тот же кадр без слоёв эффектов (честное «без / с» без повтора боя);
//   hero/  - маска героя (только его слои на чёрном, без постобработки);
//   overdraw/ - перерисовка прозрачного только слоями эффектов (URP Rendering Debugger, шкала 0..10;
//            работает в редакторе и Development Build, иначе пропускается).
// Время игры идёт ровно по 1/(fps*slow) на кадр (Time.captureDeltaTime), поэтому slow=4
// при сборке видео в fps даёт замедление 0.25x, slow=1 - обычную скорость.
// Пишет frames.csv (частицы, системы, свет эффектов по кадрам) и meta.json для scripts/vfx_review.py.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using UnityEngine;
using UnityEngine.Rendering.Universal;

namespace VfxTools
{
    [DefaultExecutionOrder(32000)] // после камер и Cinemachine
    public sealed class VfxCapture : MonoBehaviour
    {
        [Serializable]
        public class Settings
        {
            public string outDir = "VfxShots/shot";
            public int width = 1280;
            public int height = 720;
            public int fps = 60;            // частота итогового видео
            public float slow = 4f;         // 4 = 0.25x, 1 = обычная скорость
            public float seconds = 2f;      // сколько игрового времени снимать
            public LayerMask vfxLayers;     // слои эффектов: выключаются в кадре off
            public LayerMask heroLayers;    // слои героя: из них маска hero
            public bool off = true;
            public bool heroMask = true;
            public bool overdraw = true;    // только редактор и Development Build
            public int overdrawMax = 10;    // верх шкалы: всё, что >= него, - белое
            public int jpgQuality = 90;
        }

        public Settings settings;
        public bool Done { get; private set; }
        public int Frame => frame;

        Camera cam;
        RenderTexture rt;
        Texture2D tex;
        int frame, total;
        float t0, oldCaptureDelta;
        readonly StringBuilder csv = new StringBuilder();
        string dirOn, dirOff, dirHero, dirOver;
        readonly List<Behaviour> hidden = new List<Behaviour>();

        public static VfxCapture Begin(Camera camera, Settings s)
        {
            if (camera == null) throw new ArgumentNullException(nameof(camera));
            var go = new GameObject("VfxCapture");
            var c = go.AddComponent<VfxCapture>();
            c.cam = camera;
            c.settings = s;
            c.Init();
            return c;
        }

        void Init()
        {
            var s = settings;
            dirOn = Path.Combine(s.outDir, "on");
            dirOff = Path.Combine(s.outDir, "off");
            dirHero = Path.Combine(s.outDir, "hero");
            Directory.CreateDirectory(dirOn);
            if (s.off) Directory.CreateDirectory(dirOff);
            if (s.heroMask) Directory.CreateDirectory(dirHero);
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            dirOver = Path.Combine(s.outDir, "overdraw");
            if (s.overdraw) Directory.CreateDirectory(dirOver);
#else
            s.overdraw = false;
#endif
            rt = new RenderTexture(s.width, s.height, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
            rt.Create();
            tex = new Texture2D(s.width, s.height, TextureFormat.RGB24, false);
            total = Mathf.Max(1, Mathf.RoundToInt(s.seconds * s.fps * s.slow));
            oldCaptureDelta = Time.captureDeltaTime;
            Time.captureDeltaTime = 1f / (s.fps * s.slow);
            t0 = Time.time;
            csv.AppendLine("frame,game_time,particles,root_systems,vfx_alive,vfx_lights");
            AudioListener.volume = 0f; // самопроверка всегда без звука
        }

        void LateUpdate()
        {
            if (Done) return;
            if (frame >= total) { Finish(); return; }
            var name = frame.ToString("D5");
            int mask = cam.cullingMask;
            Shoot(Path.Combine(dirOn, name + ".jpg"), mask, false);
            if (settings.off)
            {
                HideVfxExtras(true);
                Shoot(Path.Combine(dirOff, name + ".jpg"), mask & ~settings.vfxLayers.value, false);
                HideVfxExtras(false);
            }
            if (settings.heroMask) Shoot(Path.Combine(dirHero, name + ".png"), settings.heroLayers.value, true);
            if (settings.overdraw) ShootOverdraw(Path.Combine(dirOver, name + ".png"));
            cam.cullingMask = mask;
            Count(name);
            frame++;
        }

        void Shoot(string path, int cullingMask, bool asMask)
        {
            var prevTarget = cam.targetTexture;
            var prevFlags = cam.clearFlags;
            var prevBg = cam.backgroundColor;
            var data = cam.GetUniversalAdditionalCameraData();
            bool prevPost = data != null && data.renderPostProcessing;
            cam.cullingMask = cullingMask;
            if (asMask)
            {
                cam.clearFlags = CameraClearFlags.SolidColor;
                cam.backgroundColor = Color.black;
                if (data != null) data.renderPostProcessing = false;
            }
            cam.targetTexture = rt;
            cam.Render();
            cam.targetTexture = prevTarget;
            if (asMask)
            {
                cam.clearFlags = prevFlags;
                cam.backgroundColor = prevBg;
                if (data != null) data.renderPostProcessing = prevPost;
            }
            var prevActive = RenderTexture.active;
            RenderTexture.active = rt;
            tex.ReadPixels(new Rect(0, 0, rt.width, rt.height), 0, 0, false);
            RenderTexture.active = prevActive;
            File.WriteAllBytes(path, asMask ? tex.EncodeToPNG() : tex.EncodeToJPG(settings.jpgQuality));
        }

        void ShootOverdraw(string path)
        {
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            var dbg = UniversalRenderPipelineDebugDisplaySettings.Instance.renderingSettings;
            var prevMode = dbg.overdrawMode;
            int prevMax = dbg.maxOverdrawCount;
            dbg.overdrawMode = DebugOverdrawMode.Transparent;
            dbg.maxOverdrawCount = settings.overdrawMax;
            try { Shoot(path, settings.vfxLayers.value, true); }
            finally { dbg.overdrawMode = prevMode; dbg.maxOverdrawCount = prevMax; }
#endif
        }

        bool InVfx(GameObject go) => (settings.vfxLayers.value & (1 << go.layer)) != 0;

        // Свет и декали слой камеры не отсекает: на кадр off выключаем их вручную и сразу возвращаем.
        void HideVfxExtras(bool hide)
        {
            if (!hide)
            {
                foreach (var b in hidden) if (b != null) b.enabled = true;
                hidden.Clear();
                return;
            }
            foreach (var l in FindObjectsByType<Light>(FindObjectsSortMode.None))
                if (l.enabled && InVfx(l.gameObject)) { l.enabled = false; hidden.Add(l); }
            foreach (var d in FindObjectsByType<DecalProjector>(FindObjectsSortMode.None))
                if (d.enabled && InVfx(d.gameObject)) { d.enabled = false; hidden.Add(d); }
        }

        void Count(string name)
        {
            int particles = 0, roots = 0, vfxAlive = 0, lights = 0;
            foreach (var ps in FindObjectsByType<ParticleSystem>(FindObjectsSortMode.None))
            {
                int n = ps.particleCount;
                particles += n;
                if (n > 0 && (ps.transform.parent == null || ps.transform.parent.GetComponentInParent<ParticleSystem>() == null)) roots++;
            }
            foreach (var ve in FindObjectsByType<UnityEngine.VFX.VisualEffect>(FindObjectsSortMode.None))
                vfxAlive += ve.aliveParticleCount;
            foreach (var l in FindObjectsByType<Light>(FindObjectsSortMode.None))
                if (l.isActiveAndEnabled && l.intensity > 0f && InVfx(l.gameObject)) lights++;
            csv.Append(name).Append(',')
               .Append((Time.time - t0).ToString("0.0000", CultureInfo.InvariantCulture)).Append(',')
               .Append(particles).Append(',').Append(roots).Append(',')
               .Append(vfxAlive).Append(',').Append(lights).AppendLine();
        }

        void Finish()
        {
            Done = true;
            Time.captureDeltaTime = oldCaptureDelta;
            File.WriteAllText(Path.Combine(settings.outDir, "frames.csv"), csv.ToString());
            var inv = CultureInfo.InvariantCulture;
            var meta = "{\n" +
                $"  \"frames\": {frame},\n" +
                $"  \"fps\": {settings.fps},\n" +
                $"  \"slow\": {settings.slow.ToString(inv)},\n" +
                $"  \"seconds\": {settings.seconds.ToString(inv)},\n" +
                $"  \"width\": {settings.width},\n  \"height\": {settings.height},\n" +
                $"  \"off\": {(settings.off ? "true" : "false")},\n" +
                $"  \"hero\": {(settings.heroMask ? "true" : "false")},\n" +
                $"  \"overdraw\": {(settings.overdraw ? "true" : "false")},\n" +
                $"  \"overdraw_max\": {settings.overdrawMax},\n" +
                $"  \"camera\": \"{cam.name}\",\n" +
                $"  \"unity\": \"{Application.unityVersion}\"\n}}\n";
            File.WriteAllText(Path.Combine(settings.outDir, "meta.json"), meta);
            if (rt != null) { rt.Release(); Destroy(rt); }
            if (tex != null) Destroy(tex);
            Debug.Log($"VFXCAPTURE DONE {Path.GetFullPath(settings.outDir)} frames={frame}");
            Destroy(gameObject);
        }

        void OnDestroy()
        {
            if (!Done) Time.captureDeltaTime = oldCaptureDelta;
        }

        /// <summary>Настройки из командной строки dev-сборки: -vfxShot DIR -vfxSlow 4 -vfxSeconds 2 -vfxSize 1280x720.</summary>
        public static bool TryFromCommandLine(Settings s)
        {
            var a = Environment.GetCommandLineArgs();
            bool found = false;
            for (int i = 0; i < a.Length - 1; i++)
            {
                var v = a[i + 1];
                switch (a[i])
                {
                    case "-vfxShot": s.outDir = v; found = true; break;
                    case "-vfxSlow": s.slow = float.Parse(v, CultureInfo.InvariantCulture); break;
                    case "-vfxSeconds": s.seconds = float.Parse(v, CultureInfo.InvariantCulture); break;
                    case "-vfxSize":
                        var p = v.Split('x');
                        s.width = int.Parse(p[0]); s.height = int.Parse(p[1]); break;
                }
            }
            return found;
        }
    }
}
