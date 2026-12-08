// Положить в Assets/Editor/ вместе с ClipsJsonImport.cs. Проверка импорта клипов в batchmode, без окна и звука:
//   Unity.exe -batchmode -projectPath <проект> -executeMethod AnimClipCheck.Run -logFile <лог> [-clipCheckOut <папка>]
// (без -nographics: нужны кадры; без -quit: метод сам закрывает Unity с кодом 0 / 1)
// Для каждого FBX с <имя>.clips.json: длина, цикл, события (имя, кадр) против описи; Avatar; прогон через
// Animator.Update шагом 1/60 с с логом событий (каждое должно прийти в свой шаг); кадры с изометрической камеры (55° вниз).
// Итог: <папка>/anim_check.txt, кадры <клип>_<кадр>.png, строка ANIM CHECK PASS / FAIL (и код выхода 0 / 1).
// Звук: AudioListener.volume = 0. Проверено на Unity 6000.3 (08.12.2026).
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.Animations;
using UnityEngine;

public static class AnimClipCheck
{
    public class EventLog : MonoBehaviour
    {
        public readonly List<string> log = new List<string>();
        public string clip; public float t;
        // Одно место для всех событий: имя функции = имя события из clips.json
        void Rec(string n, AnimationEvent e) => log.Add(FormattableString.Invariant($"{clip}|{n}|{e.intParameter}{e.stringParameter}|{t:F4}|w{e.animatorClipInfo.weight:F2}"));
        public void SwingStart(AnimationEvent e) => Rec("SwingStart", e);
        public void HitOn(AnimationEvent e) => Rec("HitOn", e);
        public void HitOff(AnimationEvent e) => Rec("HitOff", e);
        public void ComboOpen(AnimationEvent e) => Rec("ComboOpen", e);
        public void ComboClose(AnimationEvent e) => Rec("ComboClose", e);
        public void MoveCancel(AnimationEvent e) => Rec("MoveCancel", e);
        public void Step(AnimationEvent e) => Rec("Step", e);
        public void Fx(AnimationEvent e) => Rec("Fx", e);
    }

    static string Arg(string name, string def)
    {
        var a = Environment.GetCommandLineArgs();
        int i = Array.IndexOf(a, name);
        return i >= 0 && i + 1 < a.Length ? a[i + 1] : def;
    }

    public static void Run()
    {
        System.Threading.Thread.CurrentThread.CurrentCulture = CultureInfo.InvariantCulture;  // точка в числах при русской Windows
        bool ok = true;
        var report = new List<string>();
        string outDir = Path.GetFullPath(Arg("-clipCheckOut", "AnimCheck"));
        Directory.CreateDirectory(outDir);
        AudioListener.volume = 0f;
        try
        {
            foreach (var guid in AssetDatabase.FindAssets("t:Model"))
            {
                string path = AssetDatabase.GUIDToAssetPath(guid);
                var doc = ClipsJsonImport.Load(path);
                if (doc == null) continue;
                AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceUpdate);
                var mi = (ModelImporter)AssetImporter.GetAtPath(path);
                var model = AssetDatabase.LoadAssetAtPath<GameObject>(path);
                var clips = AssetDatabase.LoadAllAssetsAtPath(path).OfType<AnimationClip>().Where(c => !c.name.StartsWith("__preview__")).ToList();
                var avatar = AssetDatabase.LoadAllAssetsAtPath(path).OfType<Avatar>().FirstOrDefault();
                report.Add($"{path}: rig {mi.animationType}, avatar {(avatar ? (avatar.isValid ? (avatar.isHuman ? "humanoid ok" : "generic ok") : "НЕВЕРНЫЙ") : "нет")}");
                if (mi.animationType == ModelImporterAnimationType.Human && (avatar == null || !avatar.isValid || !avatar.isHuman)) ok = false;

                foreach (var c in doc.clips)
                {
                    var clip = clips.FirstOrDefault(x => x.name == c.name);
                    if (clip == null) { report.Add($"  {c.name}: НЕТ В FBX"); ok = false; continue; }
                    float frameT = 1f / c.fps, tol = 0.5f * frameT;
                    var errs = new List<string>();
                    if (Mathf.Abs(clip.length - c.duration_s) > tol) errs.Add($"длина {clip.length:F3} вместо {c.duration_s:F3}");
                    if (clip.isLooping != c.loop) errs.Add($"цикл {clip.isLooping} вместо {c.loop}");
                    var evs = AnimationUtility.GetAnimationEvents(clip);
                    foreach (var e in c.events ?? new ClipsJsonImport.Ev[0])
                    {
                        float want = e.frame * frameT;
                        if (!evs.Any(x => x.functionName == e.name && Mathf.Abs(x.time - want) <= tol))
                            errs.Add($"нет события {e.name}:{e.param} на кадре {e.frame}");
                    }
                    if (evs.Length != (c.events?.Length ?? 0)) errs.Add($"событий {evs.Length} вместо {c.events?.Length ?? 0}");
                    report.Add($"  {c.name}: {clip.length:F3} с, цикл {clip.isLooping}, событий {evs.Length}" + (errs.Count > 0 ? " | " + string.Join("; ", errs) : " | ok"));
                    if (errs.Count > 0) ok = false;
                }
                ok &= RuntimeEvents(model, avatar, clips, doc, outDir, report);
            }
        }
        catch (Exception ex) { report.Add("ОШИБКА: " + ex); ok = false; }
        report.Add(ok ? "ANIM CHECK PASS" : "ANIM CHECK FAIL");
        File.WriteAllLines(Path.Combine(outDir, "anim_check.txt"), report);
        foreach (var r in report) Debug.Log("[AnimClipCheck] " + r);
        EditorApplication.Exit(ok ? 0 : 1);
    }

    // Кадры клипа с изометрической камеры (55° вниз, спереди-справа): 8 кадров на клип + кадры событий
    static void Frames(GameObject go, Animator an, EventLog logc, ClipsJsonImport.Clip c, string outDir, List<string> report)
    {
        var camGo = new GameObject("check_cam"); var cam = camGo.AddComponent<Camera>();
        cam.orthographic = true; cam.clearFlags = CameraClearFlags.SolidColor; cam.backgroundColor = new Color(0.2f, 0.21f, 0.24f);
        var lightGo = new GameObject("check_light"); var light = lightGo.AddComponent<Light>(); light.type = LightType.Directional;
        lightGo.transform.rotation = Quaternion.Euler(50, -30, 0);
        var rt = new RenderTexture(384, 384, 24); cam.targetTexture = rt;
        var tex = new Texture2D(384, 384, TextureFormat.RGB24, false);
        logc.clip = "frames";
        // вне Play Mode скиннинг сам не обновляется перед Camera.Render - просим пересчитать на каждый рендер
        foreach (var smr in go.GetComponentsInChildren<SkinnedMeshRenderer>()) { smr.forceMatrixRecalculationPerRender = true; smr.updateWhenOffscreen = true; }
        try
        {
            var frames = Enumerable.Range(0, 8).Select(i => Mathf.RoundToInt(i * c.frames / 7f))
                .Concat((c.events ?? new ClipsJsonImport.Ev[0]).Select(e => e.frame)).Distinct().OrderBy(f => f).ToList();
            foreach (int f in frames)
            {
                an.Play(c.name, 0, Mathf.Min(f / (float)Mathf.Max(1, c.frames), 0.9999f)); an.Update(0f);
                var b = new Bounds(go.transform.position + Vector3.up, Vector3.one);
                foreach (var r in go.GetComponentsInChildren<Renderer>()) b.Encapsulate(r.bounds);
                cam.transform.rotation = Quaternion.Euler(55, 45 + 180, 0);   // герой Unity смотрит в +Z, камера спереди-справа сверху
                cam.transform.position = b.center - cam.transform.forward * 20f;
                cam.orthographicSize = Mathf.Max(b.extents.y, b.extents.x, b.extents.z) * 1.4f;
                cam.Render();
                RenderTexture.active = rt; tex.ReadPixels(new Rect(0, 0, 384, 384), 0, 0); tex.Apply(); RenderTexture.active = null;
                File.WriteAllBytes(Path.Combine(outDir, $"{c.name}_{f:D3}.png"), tex.EncodeToPNG());
            }
            report.Add($"  кадры {c.name}: {frames.Count} шт.");
        }
        finally
        {
            UnityEngine.Object.DestroyImmediate(camGo); UnityEngine.Object.DestroyImmediate(lightGo); rt.Release();
        }
    }

    // Прогон через настоящий Animator шагом 1/60 с: какие события пришли и когда
    static bool RuntimeEvents(GameObject model, Avatar avatar, List<AnimationClip> clips, ClipsJsonImport.Doc doc, string outDir, List<string> report)
    {
        bool ok = true;
        string ctrlPath = "Assets/__anim_check_tmp.controller";
        var ctrl = AnimatorController.CreateAnimatorControllerAtPath(ctrlPath);
        var sm = ctrl.layers[0].stateMachine;
        foreach (var clip in clips) sm.AddState(clip.name).motion = clip;
        var go = UnityEngine.Object.Instantiate(model);
        var an = go.GetComponent<Animator>() ?? go.AddComponent<Animator>();
        an.avatar = avatar; an.runtimeAnimatorController = ctrl; an.applyRootMotion = false;
        var logc = go.AddComponent<EventLog>();
        try
        {
            foreach (var c in doc.clips)
            {
                if (!clips.Any(x => x.name == c.name)) continue;
                // событие кадра 0 приходит уже в первом Update(0): лог включаем до него
                logc.clip = c.name; logc.t = 0f; int before = logc.log.Count;
                an.Rebind(); go.transform.position = Vector3.zero; go.transform.rotation = Quaternion.identity;
                an.applyRootMotion = true;   // путь корня клипа идёт в объект: так его увидит OnAnimatorMove в игре
                an.Play(c.name, 0, 0f); an.Update(0f);
                float dt = 1f / 60f;   // шаг игры 60 к/с; t - время конца шага, в котором пришло событие
                while (logc.t < c.duration_s - dt * 0.5f) { logc.t += dt; an.Update(dt); }
                var got = logc.log.Skip(before).Select(g => g.Split('|')).ToList();
                var want = (c.events ?? new ClipsJsonImport.Ev[0]).ToList();
                var late = new List<string>();
                foreach (var e in want)
                {
                    float wt = e.frame / c.fps;
                    bool hit = got.Any(g => g[1] == e.name && float.Parse(g[3], CultureInfo.InvariantCulture) >= wt - 0.001f && float.Parse(g[3], CultureInfo.InvariantCulture) <= wt + dt + 0.001f);
                    if (!hit) late.Add($"{e.name}:{e.param}@{e.frame}");
                }
                report.Add($"  Animator {c.name}: событий пришло {got.Count} из {want.Count}" +
                           (got.Count > 0 ? " | " + string.Join(", ", got.Select(g => g[1] + "@" + g[3])) : "") +
                           (late.Count > 0 ? " | не пришли в свой шаг: " + string.Join(", ", late) : ""));
                if (late.Count > 0) ok = false;
                // root motion: путь объекта в Unity против пути корня в Blender (допуск 5 см); клип на месте не уводит объект дальше 2 см
                var moved = go.transform.position; moved.y = 0f;
                float want_m = c.root_motion && c.root_displacement_m != null && c.root_displacement_m.Length >= 2
                    ? new Vector2(c.root_displacement_m[0], c.root_displacement_m[1]).magnitude : 0f;
                bool rmOk = c.root_motion ? Mathf.Abs(moved.magnitude - want_m) <= 0.05f : moved.magnitude <= 0.02f;
                report.Add($"  root motion {c.name}: в Unity {moved.magnitude:F3} м, в Blender {want_m:F3} м, поворот объекта {go.transform.eulerAngles.y:F1}°" + (rmOk ? " | ok" : " | НЕ СОВПАДАЕТ"));
                if (!rmOk) ok = false;
                go.transform.position = Vector3.zero; go.transform.rotation = Quaternion.identity; an.applyRootMotion = false;
                Frames(go, an, logc, c, outDir, report);
            }
        }
        finally
        {
            UnityEngine.Object.DestroyImmediate(go);
            AssetDatabase.DeleteAsset(ctrlPath);
        }
        return ok;
    }
}
