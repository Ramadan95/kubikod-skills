// Положить в Assets/Editor/. Рядом с FBX клипов кладут опись <имя_fbx>.clips.json (из clip_check.py навыка blender-game-animation).
// При импорте FBX: имя клипа без "Armature|", цикл, корень, события AnimationEvent (имя функции = имя события, параметр int или string).
// Меняешь clips.json - сделай Reimport у FBX (или AnimClipCheck его вызовет).
using System;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEngine;

public class ClipsJsonImport : AssetPostprocessor
{
    [Serializable] public class Ev { public string name; public string param; public int frame; public float time_s; }
    [Serializable] public class Clip { public string name; public float fps; public int frames; public float duration_s; public bool loop; public bool root_motion; public float[] root_displacement_m; public float speed_mps; public Ev[] events; }
    [Serializable] public class Doc { public float fps; public string rig; public Clip[] clips; }

    public static string JsonPathFor(string fbxPath) => Path.ChangeExtension(fbxPath, null) + ".clips.json";

    public static Doc Load(string fbxPath)
    {
        var p = JsonPathFor(fbxPath);
        return File.Exists(p) ? JsonUtility.FromJson<Doc>(File.ReadAllText(p)) : null;
    }

    // Тип рига из описи: "Humanoid" (люди) или "Generic" (существа); Avatar строится из этой же модели
    void OnPreprocessModel()
    {
        var doc = Load(assetPath);
        if (doc == null || string.IsNullOrEmpty(doc.rig)) return;
        var mi = (ModelImporter)assetImporter;
        var want = doc.rig == "Humanoid" ? ModelImporterAnimationType.Human : ModelImporterAnimationType.Generic;
        if (mi.animationType != want) { mi.animationType = want; mi.avatarSetup = ModelImporterAvatarSetup.CreateFromThisModel; }
    }

    void OnPreprocessAnimation()
    {
        var doc = Load(assetPath);
        if (doc == null) return;
        var mi = (ModelImporter)assetImporter;
        var takes = mi.defaultClipAnimations;
        var result = takes.Select(t =>
        {
            string shortName = t.takeName.Split('|').Last();
            var c = doc.clips.FirstOrDefault(x => x.name == shortName);
            if (c == null) return t;
            t.name = c.name;
            t.loopTime = c.loop;
            t.loopPose = false;                 // стык цикла сделан в Blender; Loop Pose подмешивает позу и сдвигает ступни
            // Поворот корня всегда "в позу": героя поворачивает код, иначе двойной разворот
            t.lockRootRotation = true; t.keepOriginalOrientation = true;
            // Высота: в позу, по исходнику (прыжок-удар двигает таз внутри клипа)
            t.lockRootHeightY = true; t.keepOriginalPositionY = true;
            // XZ: клипы на месте - в позу; root motion - оставить движение корня (берёт OnAnimatorMove)
            t.lockRootPositionXZ = !c.root_motion; t.keepOriginalPositionXZ = true;
            float len = Mathf.Max(1, c.frames);
            t.events = (c.events ?? new Ev[0]).Select(e =>
            {
                var ae = new AnimationEvent { functionName = e.name, time = Mathf.Clamp01(e.frame / len) };
                if (int.TryParse(e.param, out int i)) ae.intParameter = i; else ae.stringParameter = e.param ?? "";
                return ae;
            }).ToArray();
            return t;
        }).ToArray();
        mi.clipAnimations = result;
    }
}
