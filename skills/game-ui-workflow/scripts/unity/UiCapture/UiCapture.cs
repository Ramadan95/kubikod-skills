// UiCapture - снимки интерфейса без окна в нескольких разрешениях и проверка раскладки числами.
// Навык game-ui-workflow. Unity 6 + URP + UGUI/TextMeshPro. Окно не открывается, звук выключен.
//
// Как пользоваться (из PlayMode-теста, запуск Unity -batchmode без -nographics):
//   привести игру в нужное состояние (открыть паузу, начать бой с боссом...), затем
//   yield return UiCapture.Shot(new UiShotSettings { outDir = ..., screen = "hud_boss", kind = "hud",
//                                                   blocks = new[] { "HealthOrb", "FuryOrb", "SkillBar", "BossBar", "Minimap" } });
// На каждое разрешение пишет <outDir>/<screen>/<W>x<H>.png (кадр с интерфейсом), <W>x<H>_noui.png (тот же кадр без
// экранного интерфейса), <W>x<H>_ui.png (только интерфейс, с альфой) и <W>x<H>.json (найденные ошибки и прямоугольники).
// Разбор и лист «все экраны» - scripts/ui_sheet.py.
//
// Холсты Screen Space - Overlay на время съёмки переводятся в Screen Space - Camera на свою камеру (без постобработки,
// прозрачный фон), камерам ставится RenderTexture нужного размера: так CanvasScaler раскладывает интерфейс по размеру
// снимка, а не по окну batchmode. Мир и интерфейс рисуются отдельно и складываются (интерфейс не проходит Bloom и ACES,
// как и в игре с Overlay). После съёмки всё возвращается как было.
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using TMPro;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.Rendering.Universal;
using UnityEngine.UI;

namespace UiTools
{
    public sealed class UiShotSettings
    {
        public string outDir = "UiShots";
        public string screen = "screen";              // имя экрана: hud_combat, main_menu, pause, settings_audio...
        public string kind = "menu";                  // hud | menu | popup - пороги в ui_sheet.py
        public Vector2Int[] resolutions = UiCapture.Standard;
        public string[] blocks;                       // имена групп HUD для проверки перекрытия; null - дети корневых холстов
        public float safeMargin = 0.02f;              // поле безопасной зоны, доля высоты кадра
        public float maxAspect = 3440f / 1440f;       // шире (32:9) - безопасная зона сужается до 3440x1440 по центру
        public float minTextPx1080 = 14f;             // меньше этого (пересчёт на высоту кадра) - WARN, меньше 0.75 от него - FAIL
        public bool? checkNavigation;                 // проход геймпадом; по умолчанию для kind=menu и popup
        public int settleFrames = 3;                  // кадров на перестройку раскладки после смены размера
    }

    [Serializable] public class UiIssue { public string sev, type, path, msg; public float x, y, w, h; }
    [Serializable] public class UiItem { public string kind, path, text; public float x, y, w, h, px; }
    [Serializable] public class UiReport
    {
        public string screen, kind; public int width, height; public float safeX, safeY, safeW, safeH;
        public int fails, warns, texts, selectables, raycastNoise;
        public List<UiIssue> issues = new List<UiIssue>();
        public List<UiItem> items = new List<UiItem>();
    }

    public static class UiCapture
    {
        public static readonly Vector2Int[] Standard = { new Vector2Int(1920, 1080), new Vector2Int(2560, 1440), new Vector2Int(3440, 1440) };

        struct CanvasState { public Canvas c; public RenderMode mode; public Camera cam; public float plane; }

        public static IEnumerator Shot(UiShotSettings s)
        {
            string dir = Path.Combine(s.outDir, s.screen);
            Directory.CreateDirectory(dir);
            float oldVolume = AudioListener.volume;
            AudioListener.volume = 0f;

            // базовые камеры игры по порядку depth; если камер нет (меню без 3D) - своя чёрная
            var baseCams = Camera.allCameras
                .Where(c => c.enabled && c.targetTexture == null && c.GetUniversalAdditionalCameraData().renderType == CameraRenderType.Base)
                .OrderBy(c => c.depth).ToList();
            GameObject tempBase = null;
            if (baseCams.Count == 0)
            {
                tempBase = new GameObject("UiCaptureBlack");
                var bc = tempBase.AddComponent<Camera>();
                bc.clearFlags = CameraClearFlags.SolidColor; bc.backgroundColor = Color.black; bc.cullingMask = 0;
                baseCams.Add(bc);
            }

            // своя камера для экранных холстов: отдельный проход без постобработки в прозрачную текстуру.
            var uiGo = new GameObject("UiCaptureCam");
            // У начала координат и ортографическая: камера далеко от нуля (пробовали y=-50000) даёт нехватку точности float,
            // вершины букв прыгают по сетке в несколько пикселей - буквы разного роста. Мир она не видит (только слой UI).
            uiGo.transform.SetPositionAndRotation(Vector3.zero, Quaternion.identity);
            var ui = uiGo.AddComponent<Camera>();
            ui.orthographic = true;
            ui.clearFlags = CameraClearFlags.SolidColor; ui.backgroundColor = new Color(0, 0, 0, 0);
            ui.allowHDR = false; ui.allowMSAA = false;
            ui.nearClipPlane = 0.1f; ui.farClipPlane = 10f;
            ui.depth = baseCams.Max(c => c.depth) + 100;
            var uiData = ui.GetUniversalAdditionalCameraData();
            uiData.renderPostProcessing = false; uiData.antialiasing = AntialiasingMode.None;

            var states = new List<CanvasState>();
            int uiMask = 0;
            foreach (var cv in UnityEngine.Object.FindObjectsByType<Canvas>(FindObjectsInactive.Exclude, FindObjectsSortMode.None))
            {
                if (!cv.isRootCanvas) continue;
                if (cv.renderMode == RenderMode.ScreenSpaceOverlay || (cv.renderMode == RenderMode.ScreenSpaceCamera && cv.worldCamera == null))
                {
                    states.Add(new CanvasState { c = cv, mode = cv.renderMode, cam = cv.worldCamera, plane = cv.planeDistance });
                    cv.renderMode = RenderMode.ScreenSpaceCamera;
                    cv.worldCamera = ui;
                    cv.planeDistance = 1f;
                    uiMask |= 1 << cv.gameObject.layer;
                }
            }
            ui.cullingMask = uiMask == 0 ? (1 << 5) : uiMask;

            var prevTargets = baseCams.ToDictionary(c => c, c => c.targetTexture);
            foreach (var res in s.resolutions)
            {
                var rt = new RenderTexture(res.x, res.y, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
                var rtUi = new RenderTexture(res.x, res.y, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
                rt.Create(); rtUi.Create();
                foreach (var c in baseCams) c.targetTexture = rt;
                ui.targetTexture = rtUi;   // CanvasScaler и WorldToScreenPoint берут размер этой текстуры, а не окна batchmode
                for (int i = 0; i < Mathf.Max(1, s.settleFrames); i++) { yield return null; Canvas.ForceUpdateCanvases(); }

                var report = Audit(s, res.x, res.y);
                string stem = Path.Combine(dir, $"{res.x}x{res.y}");
                foreach (var cv in ScreenCanvases()) foreach (var g in cv.GetComponentsInChildren<Graphic>(false)) g.SetAllDirty();
                yield return null;                                // сетки после проверки пересобираются движком, а не нашими ForceMeshUpdate
                Canvas.ForceUpdateCanvases();

                foreach (var c in baseCams) c.Render();          // мир (холсты ушли на нашу камеру, сюда не попадают)
                var world = Read(rt, TextureFormat.RGB24);
                ui.Render();                                      // интерфейс на прозрачном фоне
                var layer = Read(rtUi, TextureFormat.RGBA32);
                File.WriteAllBytes(stem + "_noui.png", world.EncodeToPNG());
                File.WriteAllBytes(stem + "_ui.png", layer.EncodeToPNG());
                File.WriteAllBytes(stem + ".png", Compose(world, layer).EncodeToPNG());
                UnityEngine.Object.Destroy(world); UnityEngine.Object.Destroy(layer);

                File.WriteAllText(stem + ".json", JsonUtility.ToJson(report, true));
                Debug.Log($"UICAPTURE {s.screen} {res.x}x{res.y} fails={report.fails} warns={report.warns} -> {stem}.png");

                foreach (var c in baseCams) c.targetTexture = prevTargets[c];
                ui.targetTexture = null;
                rt.Release(); rtUi.Release(); UnityEngine.Object.Destroy(rt); UnityEngine.Object.Destroy(rtUi);
            }

            foreach (var st in states)
            {
                if (st.c == null) continue;
                st.c.renderMode = st.mode; st.c.worldCamera = st.cam; st.c.planeDistance = st.plane;
            }
            UnityEngine.Object.Destroy(uiGo);
            if (tempBase != null) UnityEngine.Object.Destroy(tempBase);
            AudioListener.volume = oldVolume;
            yield return null;
        }

        static Texture2D Read(RenderTexture rt, TextureFormat f)
        {
            var tex = new Texture2D(rt.width, rt.height, f, false);
            var prev = RenderTexture.active;
            RenderTexture.active = rt;
            tex.ReadPixels(new Rect(0, 0, rt.width, rt.height), 0, 0, false);
            tex.Apply(false);
            RenderTexture.active = prev;
            return tex;
        }

        // шейдеры UI и TMP пишут цвет, уже умноженный на альфу (Blend One OneMinusSrcAlpha): итог = ui + мир * (1 - a)
        static Texture2D Compose(Texture2D world, Texture2D layer)
        {
            var w = world.GetPixels32(); var u = layer.GetPixels32();
            for (int i = 0; i < w.Length; i++)
            {
                int a = u[i].a; if (a == 0) continue;
                int k = 255 - a;
                w[i] = new Color32((byte)Mathf.Min(255, u[i].r + w[i].r * k / 255), (byte)Mathf.Min(255, u[i].g + w[i].g * k / 255),
                                   (byte)Mathf.Min(255, u[i].b + w[i].b * k / 255), 255);
            }
            var o = new Texture2D(world.width, world.height, TextureFormat.RGB24, false);
            o.SetPixels32(w); o.Apply(false);
            return o;
        }

        static List<Canvas> ScreenCanvases() =>
            UnityEngine.Object.FindObjectsByType<Canvas>(FindObjectsInactive.Exclude, FindObjectsSortMode.None)
                .Where(c => c.isRootCanvas && c.enabled && c.renderMode != RenderMode.WorldSpace).ToList();

        // ---------- проверка раскладки ----------

        static Rect ScreenRect(RectTransform t, Camera cam, Rect? local = null)
        {
            var r = local ?? t.rect;
            var pts = new[] { new Vector3(r.xMin, r.yMin), new Vector3(r.xMin, r.yMax), new Vector3(r.xMax, r.yMin), new Vector3(r.xMax, r.yMax) };
            float x0 = float.MaxValue, y0 = float.MaxValue, x1 = float.MinValue, y1 = float.MinValue;
            foreach (var p in pts)
            {
                var sp = RectTransformUtility.WorldToScreenPoint(cam, t.TransformPoint(p));
                x0 = Mathf.Min(x0, sp.x); y0 = Mathf.Min(y0, sp.y); x1 = Mathf.Max(x1, sp.x); y1 = Mathf.Max(y1, sp.y);
            }
            return Rect.MinMaxRect(x0, y0, x1, y1);
        }

        static string PathOf(Transform t)
        {
            var parts = new List<string>();
            for (var x = t; x != null; x = x.parent) parts.Add(x.name);
            parts.Reverse();
            return string.Join("/", parts);
        }

        static bool Visible(Graphic g) =>
            g.isActiveAndEnabled && g.color.a > 0.01f && g.canvasRenderer.GetInheritedAlpha() > 0.01f && !g.canvasRenderer.cull;

        static float Area(Rect r) => Mathf.Max(0, r.width) * Mathf.Max(0, r.height);
        static float Inter(Rect a, Rect b)
        {
            float w = Mathf.Min(a.xMax, b.xMax) - Mathf.Max(a.xMin, b.xMin);
            float h = Mathf.Min(a.yMax, b.yMax) - Mathf.Max(a.yMin, b.yMin);
            return w > 0 && h > 0 ? w * h : 0f;
        }

        static void Add(UiReport rep, string sev, string type, Transform t, Rect r, string msg)
        {
            rep.issues.Add(new UiIssue { sev = sev, type = type, path = t != null ? PathOf(t) : "", msg = msg,
                x = r.x, y = rep.height - r.yMax, w = r.width, h = r.height });   // y от верхнего края, как в картинке
            if (sev == "FAIL") rep.fails++; else rep.warns++;
        }

        static void Item(UiReport rep, string kind, Transform t, Rect r, string text = null, float px = 0)
        {
            rep.items.Add(new UiItem { kind = kind, path = PathOf(t), text = text, px = px, x = r.x, y = rep.height - r.yMax, w = r.width, h = r.height });
        }

        // прямоугольник маски (RectMask2D / Mask), которая обрезает элемент; null - не обрезается
        static Rect? ClipRect(Transform t, Camera cam)
        {
            for (var p = t.parent; p != null; p = p.parent)
            {
                if (p.GetComponent<RectMask2D>() is RectMask2D m && m.isActiveAndEnabled) return ScreenRect((RectTransform)p, cam);
                if (p.GetComponent<Mask>() is Mask mk && mk.isActiveAndEnabled) return ScreenRect((RectTransform)p, cam);
            }
            return null;
        }

        static UiReport Audit(UiShotSettings s, int W, int H)
        {
            var rep = new UiReport { screen = s.screen, kind = s.kind, width = W, height = H };
            float m = s.safeMargin * H;
            float safeW = Mathf.Min(W, H * s.maxAspect) - 2 * m;
            var safe = new Rect((W - safeW) / 2f, m, safeW, H - 2 * m);
            rep.safeX = safe.x; rep.safeY = H - safe.yMax; rep.safeW = safe.width; rep.safeH = safe.height;
            var screen = new Rect(0, 0, W, H);
            float minPx = s.minTextPx1080 * H / 1080f;

            var texts = new List<(TMP_Text t, Rect r)>();
            foreach (var cv in ScreenCanvases())
            {
                var cam = cv.renderMode == RenderMode.ScreenSpaceOverlay ? null : cv.worldCamera;
                foreach (var g in cv.GetComponentsInChildren<Graphic>(false))
                {
                    if (!Visible(g)) continue;
                    var r = ScreenRect(g.rectTransform, cam);
                    if (r.width < 1 || r.height < 1) continue;
                    var clip = ClipRect(g.transform, cam);
                    bool important = g is TMP_Text || g.GetComponentInParent<Selectable>() != null;
                    bool background = r.width >= 0.9f * W && r.height >= 0.9f * H;
                    if (g.raycastTarget && g.GetComponentInParent<Selectable>() == null && !(g is TMP_Text) && !background) rep.raycastNoise++;

                    if (g is Text legacy)
                        Add(rep, "WARN", "legacy_text", g.transform, r, "старый UI.Text - заменить на TextMeshPro");

                    if (!background)
                    {
                        var vis = clip.HasValue ? Rect.MinMaxRect(Mathf.Max(r.xMin, clip.Value.xMin), Mathf.Max(r.yMin, clip.Value.yMin),
                                                                  Mathf.Min(r.xMax, clip.Value.xMax), Mathf.Min(r.yMax, clip.Value.yMax)) : r;
                        bool off = vis.xMin < -2 || vis.yMin < -2 || vis.xMax > W + 2 || vis.yMax > H + 2;
                        if (off && Area(vis) > 0)
                            Add(rep, important ? "FAIL" : "WARN", "offscreen", g.transform, vis,
                                $"за краем кадра: видно {Inter(vis, screen) / Mathf.Max(1, Area(vis)) * 100f:F0}%");
                        else if (important && Area(vis) > 0 && (vis.xMin < safe.xMin - 1 || vis.xMax > safe.xMax + 1 || vis.yMin < safe.yMin - 1 || vis.yMax > safe.yMax + 1))
                            Add(rep, "WARN", "outside_safe", g.transform, vis, "вне безопасной зоны");
                    }

                    if (g is TMP_Text t)
                    {
                        if (string.IsNullOrWhiteSpace(t.text)) continue;
                        t.ForceMeshUpdate();
                        rep.texts++;
                        var local = t.rectTransform.rect;
                        var tb = t.textBounds;
                        Rect tr = r;
                        if (tb.size.x > 0.01f && tb.size.y > 0.01f)
                        {
                            var tl = Rect.MinMaxRect(tb.min.x, tb.min.y, tb.max.x, tb.max.y);
                            tr = ScreenRect(t.rectTransform, cam, tl);
                            float tolX = 2f, tolY = Mathf.Max(2f, 0.2f * t.fontSize);   // строка TMP выше кегля - небольшой вылет по высоте нормален
                            if (tl.xMin < local.xMin - tolX || tl.xMax > local.xMax + tolX || tl.yMin < local.yMin - tolY || tl.yMax > local.yMax + tolY)
                                Add(rep, "FAIL", "text_overflow", t.transform, tr, $"текст вылез за свою рамку: «{Short(t.text)}» (текст {tl.xMin:F0}..{tl.xMax:F0} x {tl.yMin:F0}..{tl.yMax:F0}, рамка {local.xMin:F0}..{local.xMax:F0} x {local.yMin:F0}..{local.yMax:F0})");
                        }
                        // буквы из чужого шрифта: в основном шрифте нет знака, TMP взял запасной (обычно LiberationSans) - вид и рост букв другие
                        var alien = new System.Text.StringBuilder();
                        for (int ci = 0; ci < t.textInfo.characterCount; ci++)
                        {
                            var info = t.textInfo.characterInfo[ci];
                            if (info.isVisible && info.fontAsset != null && info.fontAsset != t.font && alien.Length < 12) alien.Append(info.character);
                        }
                        if (alien.Length > 0)
                            Add(rep, "FAIL", "text_fallback_font", t.transform, r,
                                $"буквы «{alien}» взяты из другого шрифта ({t.textInfo.characterInfo.First(x => x.isVisible && x.fontAsset != t.font).fontAsset.name}) - добавить их в атлас основного");
                        if (t.isTextTruncated)
                            Add(rep, "FAIL", "text_truncated", t.transform, r, $"текст обрезан: «{Short(t.text)}»");
                        float pxPerUnit = local.height > 0.01f ? r.height / local.height : 1f;
                        float px = t.fontSize * pxPerUnit;
                        if (px < 0.75f * minPx) Add(rep, "FAIL", "text_small", t.transform, tr, $"шрифт {px:F0} px, нужно от {minPx:F0}");
                        else if (px < minPx) Add(rep, "WARN", "text_small", t.transform, tr, $"шрифт {px:F0} px, нужно от {minPx:F0}");
                        // текст вылез из своей подложки (ближайший родитель с видимой картинкой)
                        var bg = t.transform.parent != null ? t.transform.parent.GetComponentInParent<Image>() : null;
                        if (bg != null && Visible(bg))
                        {
                            var br = ScreenRect(bg.rectTransform, cam);
                            if (br.width < 0.9f * W && Inter(tr, br) < Area(tr) * 0.97f)
                                Add(rep, "WARN", "text_outside_panel", t.transform, tr, $"текст выходит за подложку «{bg.name}»");
                        }
                        texts.Add((t, tr));
                        Item(rep, "text", t.transform, tr, t.text, px);
                    }
                }
            }

            // тексты наезжают друг на друга
            for (int i = 0; i < texts.Count; i++)
                for (int j = i + 1; j < texts.Count; j++)
                {
                    var a = texts[i]; var b = texts[j];
                    if (a.t.transform.IsChildOf(b.t.transform) || b.t.transform.IsChildOf(a.t.transform)) continue;
                    float inter = Inter(a.r, b.r);
                    if (inter > 0.15f * Mathf.Min(Area(a.r), Area(b.r)))
                        Add(rep, "FAIL", "text_overlap", a.t.transform, a.r, $"текст наезжает на «{b.t.name}»");
                }

            // блоки HUD перекрываются
            var blocks = FindBlocks(s, W, H);
            foreach (var bl in blocks) Item(rep, "block", bl.t, bl.r);
            for (int i = 0; i < blocks.Count; i++)
                for (int j = i + 1; j < blocks.Count; j++)
                {
                    float inter = Inter(blocks[i].r, blocks[j].r);
                    if (inter > 0.02f * Mathf.Min(Area(blocks[i].r), Area(blocks[j].r)))
                        Add(rep, "FAIL", "block_overlap", blocks[i].t, blocks[i].r, $"блок «{blocks[i].t.name}» перекрывает «{blocks[j].t.name}»");
                }
            if (s.blocks != null)
                foreach (var name in s.blocks)
                    if (!blocks.Any(b => b.t.name == name))
                        Add(rep, "WARN", "block_missing", null, new Rect(0, 0, 0, 0), $"блок «{name}» не найден или не виден");

            // проход геймпадом: от первой выбранной кнопки по стрелкам до всех кнопок экрана
            var sels = Selectable.allSelectablesArray.Where(x => x.IsInteractable() && x.isActiveAndEnabled
                         && x.GetComponentInParent<Canvas>() is Canvas c && c.rootCanvas.renderMode != RenderMode.WorldSpace).ToList();
            rep.selectables = sels.Count;
            bool nav = s.checkNavigation ?? (s.kind == "menu" || s.kind == "popup");
            if (nav && sels.Count > 0)
            {
                var es = EventSystem.current;
                var start = es != null ? (es.currentSelectedGameObject ?? es.firstSelectedGameObject) : null;
                var st = start != null ? start.GetComponent<Selectable>() : null;
                if (st == null || !sels.Contains(st))
                    Add(rep, "FAIL", "nav_no_start", null, new Rect(0, 0, 0, 0), "нет выбранной кнопки при открытии - геймпад ничего не выделит");
                else
                {
                    var seen = new HashSet<Selectable> { st };
                    var q = new Queue<Selectable>(); q.Enqueue(st);
                    while (q.Count > 0)
                    {
                        var x = q.Dequeue();
                        foreach (var n in new[] { x.FindSelectableOnUp(), x.FindSelectableOnDown(), x.FindSelectableOnLeft(), x.FindSelectableOnRight() })
                            if (n != null && seen.Add(n)) q.Enqueue(n);
                    }
                    foreach (var x in sels.Where(x => !seen.Contains(x)))
                    {
                        var c = x.GetComponentInParent<Canvas>().rootCanvas;
                        Add(rep, "FAIL", "nav_unreachable", x.transform, ScreenRect((RectTransform)x.transform, c.worldCamera), "геймпадом не дойти от первой кнопки");
                    }
                }
            }
            return rep;
        }

        static string Short(string s) => s.Length > 40 ? s.Substring(0, 40) + "…" : s;

        static List<(Transform t, Rect r)> FindBlocks(UiShotSettings s, int W, int H)
        {
            var res = new List<(Transform, Rect)>();
            IEnumerable<Transform> cands;
            var canv = ScreenCanvases();
            if (s.blocks != null)
                cands = canv.SelectMany(c => c.GetComponentsInChildren<RectTransform>(false)).Where(t => s.blocks.Contains(t.name)).Cast<Transform>();
            else
                cands = canv.SelectMany(c => c.transform.Cast<Transform>()).Where(t => t.gameObject.activeInHierarchy);
            foreach (var t in cands)
            {
                var cv = t.GetComponentInParent<Canvas>().rootCanvas;
                var cam = cv.renderMode == RenderMode.ScreenSpaceOverlay ? null : cv.worldCamera;
                Rect u = default; bool any = false;
                foreach (var g in t.GetComponentsInChildren<Graphic>(false))
                {
                    if (!Visible(g)) continue;
                    var r = ScreenRect(g.rectTransform, cam);
                    if (r.width < 1 || r.height < 1) continue;
                    u = any ? Rect.MinMaxRect(Mathf.Min(u.xMin, r.xMin), Mathf.Min(u.yMin, r.yMin), Mathf.Max(u.xMax, r.xMax), Mathf.Max(u.yMax, r.yMax)) : r;
                    any = true;
                }
                if (!any) continue;
                if (s.blocks == null && Area(u) > 0.6f * W * H) continue;   // фон и затемнение - не блок
                res.Add((t, u));
            }
            return res;
        }
    }
}
