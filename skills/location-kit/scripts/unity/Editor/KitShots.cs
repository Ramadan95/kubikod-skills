// Кадры локации с игровой камеры без окна: в каждой точке три кадра для frame_check.py -
// full (как есть), empty (у персонажей выключены только Renderer, свет остаётся), mask (только
// персонажи на чёрном). Кладётся в Assets/<...>/Editor/. Запуск (БЕЗ -nographics - иначе нечем рисовать):
//   Unity.exe -batchmode -projectPath <проект> -executeMethod KitShots.RunFromArgs
//     -kitScene Assets/Scenes/Crypt_01.unity -kitOut <папка> [-kitPoints auto] [-kitLayers Hero,Enemy]
//     [-kitTilt 55] [-kitFov 35] [-kitSpan 13] [-kitYaw -45] [-kitW 2560] [-kitH 1440] -logFile <out>/shots.log
// Точки: auto = "M_*" под Markers (до 6: старт, пачки, элита, босс, лут), иначе список "x,z;x,z". Камера - как в игре: наклон tilt,
// вертикальный FOV, по вертикали кадра видно span м пола, yaw - куда смотрит камера вокруг Y: 0 = с юга на
// север (+Z), -45 = с юго-востока на северо-запад (под это рассчитаны ближние стороны S,E в layout_plan.py).
// Ставь числа своей игры. Если в сцене есть камера с тегом MainCamera - берутся её настройки
// (постобработка URP, фон, culling), меняется только положение.
// Персонажи - объекты на слоях из -kitLayers. Для «пустого пола» в сцене поставь героя и пачку врагов
// у точки заранее (или своим кодом перед съёмкой): этот скрипт их не создаёт.
// Проверено 08.12.2026 в Unity 6000.3.23f1 (встроенный конвейер, batchmode). В URP Camera.Render
// в batchmode проверен навыком game-vfx (VfxCapture).
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

public static class KitShots
{
    static string Arg(string k, string d) { var a = Environment.GetCommandLineArgs(); int i = Array.IndexOf(a, k); return i >= 0 && i + 1 < a.Length ? a[i + 1] : d; }
    static float F(string k, float d) => float.Parse(Arg(k, d.ToString(System.Globalization.CultureInfo.InvariantCulture)), System.Globalization.CultureInfo.InvariantCulture);

    public static void RunFromArgs()
    {
        int code = 0;
        try
        {
            EditorSceneManager.OpenScene(Arg("-kitScene", null), OpenSceneMode.Single);
            int n = Shoot(Arg("-kitOut", "Shots"), Arg("-kitPoints", "auto"), Arg("-kitLayers", "Hero,Enemy"),
                          F("-kitTilt", 55), F("-kitFov", 35), F("-kitSpan", 13), F("-kitYaw", -45),
                          (int)F("-kitW", 2560), (int)F("-kitH", 1440));
            Debug.Log($"KIT SHOTS PASS: {n} точек");
        }
        catch (Exception e) { Debug.LogError("KIT SHOTS FAIL: " + e); code = 1; }
        if (Application.isBatchMode) EditorApplication.Exit(code);
    }

    static readonly string[] Order = { "M_hero_start", "M_enemy_pack", "M_elite", "M_boss", "M_loot_chest" };
    static int Prio(string n) { for (int i = 0; i < Order.Length; i++) if (n.StartsWith(Order[i])) return i; return Order.Length; }

    public static int Shoot(string outDir, string points, string layers, float tilt, float fov, float span, float yaw, int w, int h)
    {
        Directory.CreateDirectory(outDir);
        var pts = new List<(string, Vector3)>();
        if (points == "auto")
        {
            foreach (var t in UnityEngine.Object.FindObjectsByType<Transform>(FindObjectsInactive.Exclude, FindObjectsSortMode.None)
                         .Where(t => t.name.StartsWith("M_") && t.parent != null && t.parent.name == "Markers")
                         .OrderBy(t => Prio(t.name)).ThenBy(t => t.name).Take(6))
                pts.Add((t.name, t.position));
        }
        else
        {
            int i = 0;
            foreach (var p in points.Split(';'))
            {
                var xz = p.Split(',').Select(v => float.Parse(v, System.Globalization.CultureInfo.InvariantCulture)).ToArray();
                pts.Add(($"P{++i:00}", new Vector3(xz[0], 0, xz[1])));
            }
        }
        int charMask = 0;
        foreach (var l in layers.Split(',')) { int li = LayerMask.NameToLayer(l.Trim()); if (li >= 0) charMask |= 1 << li; }

        var main = Camera.main;
        var go = new GameObject("KitShotsCam");
        var cam = go.AddComponent<Camera>();
        if (main != null) { cam.CopyFrom(main); main.enabled = false; }
        cam.fieldOfView = fov;
        cam.nearClipPlane = 0.3f; cam.farClipPlane = 200f;
        var rt = new RenderTexture(w, h, 24, RenderTextureFormat.ARGB32) { antiAliasing = 4 };
        cam.targetTexture = rt;
        float dist = span * Mathf.Sin(tilt * Mathf.Deg2Rad) / (2f * Mathf.Tan(fov * 0.5f * Mathf.Deg2Rad));
        var charRenderers = UnityEngine.Object.FindObjectsByType<Renderer>(FindObjectsSortMode.None)
            .Where(r => ((1 << r.gameObject.layer) & charMask) != 0).ToArray();

        foreach (var (name, p) in pts)
        {
            var rot = Quaternion.Euler(tilt, yaw, 0f);
            cam.transform.SetPositionAndRotation(p - rot * Vector3.forward * dist, rot);
            int mask0 = cam.cullingMask; var clear0 = cam.clearFlags; var bg0 = cam.backgroundColor;
            Save(cam, rt, Path.Combine(outDir, $"{name}_full.png"));
            foreach (var r in charRenderers) r.enabled = false;
            Save(cam, rt, Path.Combine(outDir, $"{name}_empty.png"));
            foreach (var r in charRenderers) r.enabled = true;
            cam.cullingMask = charMask; cam.clearFlags = CameraClearFlags.SolidColor; cam.backgroundColor = Color.black;
            Save(cam, rt, Path.Combine(outDir, $"{name}_mask.png"));
            cam.cullingMask = mask0; cam.clearFlags = clear0; cam.backgroundColor = bg0;
        }
        if (main != null) main.enabled = true;
        UnityEngine.Object.DestroyImmediate(go);
        rt.Release();
        return pts.Count;
    }

    static void Save(Camera cam, RenderTexture rt, string path)
    {
        cam.Render();
        var prev = RenderTexture.active; RenderTexture.active = rt;
        var tex = new Texture2D(rt.width, rt.height, TextureFormat.RGB24, false);
        tex.ReadPixels(new Rect(0, 0, rt.width, rt.height), 0, 0); tex.Apply();
        RenderTexture.active = prev;
        File.WriteAllBytes(path, tex.EncodeToPNG());
        UnityEngine.Object.DestroyImmediate(tex);
    }
}
