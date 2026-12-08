// Сборка уровня из placements.json (location-kit/scripts/layout_plan.py) в сцену Unity.
// Кладётся в Assets/<...>/Editor/. Запуск без окна:
//   Unity.exe -batchmode -nographics -projectPath <проект> -executeMethod KitLevelBuilder.BuildFromArgs
//     -kitPlan <путь>/placements.json -kitModules Assets/Art/Env/Crypt -kitScene Assets/Scenes/Crypt_01.unity
//     [-kitRoot Level_Generated] -logFile <out>/build.log -quit
// Что делает:
//  - открывает сцену (или создаёт новую), удаляет ТОЛЬКО свой корень kitRoot и строит его заново:
//    ручная правка вне корня не трогается; правки внутри корня теряются - их делай в плане;
//  - на каждый модуль ищет <kitModules>/<name>.prefab, иначе <name>.fbx, ставит позицию и rotY;
//  - архитектуре (всё, кроме разрушаемых пропсов и факелов) ставит Static: батчинг, GI, окклюзия;
//  - отметки (hero_start, enemy_pack, elite, boss, loot_chest, ...) - пустые объекты "M_<kind>_<n>"
//    под "<kitRoot>/Markers": их ищет код игры по имени или компонентом, который вешает игра;
//  - если в проекте есть пакет AI Navigation - вешает на корень NavMeshSurface (геометрия =
//    Physics Colliders, т.е. только видимые формы со столкновением) и печёт NavMesh;
//  - проверяет путь по NavMesh от hero_start до каждой отметки (KIT PATH FAIL - недостижима);
//  - печатает KIT BUILD PASS/FAIL, число модулей, ненайденные модули.
// Проверено 08.12.2026: Unity 6000.3.23f1, AI Navigation 2.0.14, batchmode -nographics.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

public static class KitLevelBuilder
{
    [Serializable] class Plan { public float grid; public Module[] modules; public Marker[] markers; }
    [Serializable] class Module { public string role; public string name; public float x, y, z, rotY; public bool destructible; }
    [Serializable] class Marker { public string kind; public float x, z; }

    static string Arg(string key, string def = null)
    {
        var a = Environment.GetCommandLineArgs();
        int i = Array.IndexOf(a, key);
        return i >= 0 && i + 1 < a.Length ? a[i + 1] : def;
    }

    public static void BuildFromArgs()
    {
        bool ok = Build(Arg("-kitPlan"), Arg("-kitModules"), Arg("-kitScene"), Arg("-kitRoot", "Level_Generated"));
        if (Application.isBatchMode) EditorApplication.Exit(ok ? 0 : 1);
    }

    public static bool Build(string planPath, string modulesFolder, string scenePath, string rootName)
    {
        if (string.IsNullOrEmpty(planPath) || !File.Exists(planPath)) { Debug.LogError("KIT BUILD FAIL: нет -kitPlan " + planPath); return false; }
        var plan = JsonUtility.FromJson<Plan>(File.ReadAllText(planPath));
        var scene = File.Exists(scenePath)
            ? EditorSceneManager.OpenScene(scenePath, OpenSceneMode.Single)
            : EditorSceneManager.NewScene(NewSceneSetup.DefaultGameObjects, NewSceneMode.Single);

        foreach (var go in scene.GetRootGameObjects().Where(g => g.name == rootName).ToArray())
            UnityEngine.Object.DestroyImmediate(go);
        var root = new GameObject(rootName);
        var groups = new Dictionary<string, Transform>();
        Transform Group(string n)
        {
            if (!groups.TryGetValue(n, out var t)) { t = new GameObject(n).transform; t.SetParent(root.transform, false); groups[n] = t; }
            return t;
        }

        var cache = new Dictionary<string, GameObject>();
        var missing = new HashSet<string>();
        int placed = 0;
        foreach (var m in plan.modules)
        {
            if (!cache.TryGetValue(m.name, out var src))
            {
                src = AssetDatabase.LoadAssetAtPath<GameObject>($"{modulesFolder}/{m.name}.prefab")
                   ?? AssetDatabase.LoadAssetAtPath<GameObject>($"{modulesFolder}/{m.name}.fbx");
                cache[m.name] = src;
            }
            if (src == null) { missing.Add(m.name); continue; }
            var inst = (GameObject)PrefabUtility.InstantiatePrefab(src, Group(m.role).gameObject.scene);
            inst.transform.SetParent(Group(m.role), false);
            inst.transform.SetPositionAndRotation(new Vector3(m.x, m.y, m.z), Quaternion.Euler(0f, m.rotY, 0f));
            bool isStatic = !m.destructible && m.role != "torch" && m.role != "crate" && m.role != "barrel";
            if (isStatic)
            {
                var flags = StaticEditorFlags.BatchingStatic | StaticEditorFlags.ContributeGI
                          | StaticEditorFlags.OccluderStatic | StaticEditorFlags.OccludeeStatic
                          | StaticEditorFlags.ReflectionProbeStatic;
                foreach (var t in inst.GetComponentsInChildren<Transform>(true))
                    GameObjectUtility.SetStaticEditorFlags(t.gameObject, flags);
            }
            placed++;
        }

        var counts = new Dictionary<string, int>();
        foreach (var mk in plan.markers ?? new Marker[0])
        {
            counts.TryGetValue(mk.kind, out int n);
            counts[mk.kind] = n + 1;
            var go = new GameObject($"M_{mk.kind}_{n + 1:00}");
            go.transform.SetParent(Group("Markers"), false);
            go.transform.position = new Vector3(mk.x, 0f, mk.z);
        }

        Directory.CreateDirectory(Path.GetDirectoryName(scenePath));
        EditorSceneManager.SaveScene(scene, scenePath);       // сначала сохранить: NavMesh ляжет рядом со сценой
        string nav = BakeNavMesh(root);
        EditorSceneManager.MarkSceneDirty(scene);
        EditorSceneManager.SaveScene(scene, scenePath);
        var unreachable = CheckPaths(plan);
        bool ok = missing.Count == 0 && placed > 0 && unreachable.Count == 0;
        foreach (var u in unreachable) Debug.LogError("KIT PATH FAIL: " + u);
        Debug.Log($"KIT BUILD {(ok ? "PASS" : "FAIL")}: placed {placed}/{plan.modules.Length}, markers {plan.markers?.Length ?? 0}, navmesh: {nav}"
                  + (missing.Count > 0 ? ", нет модулей: " + string.Join(", ", missing) : ""));
        return ok;
    }

    // Путь по NavMesh от старта героя до каждой отметки (кроме завалов и факелов).
    static List<string> CheckPaths(Plan plan)
    {
        var bad = new List<string>();
        var tri = UnityEngine.AI.NavMesh.CalculateTriangulation();
        if (tri.indices.Length == 0 || plan.markers == null) return bad;
        var start = plan.markers.FirstOrDefault(m => m.kind == "hero_start");
        if (start == null) { bad.Add("нет hero_start"); return bad; }
        var path = new UnityEngine.AI.NavMeshPath();
        foreach (var m in plan.markers)
        {
            if (m.kind == "rubble" || m.kind == "torch" || m == start) continue;
            if (!UnityEngine.AI.NavMesh.SamplePosition(new Vector3(m.x, 0f, m.z), out var hit, 1.5f, UnityEngine.AI.NavMesh.AllAreas))
            { bad.Add($"{m.kind} ({m.x}, {m.z}) не на NavMesh"); continue; }
            UnityEngine.AI.NavMesh.SamplePosition(new Vector3(start.x, 0f, start.z), out var s0, 1.5f, UnityEngine.AI.NavMesh.AllAreas);
            if (!UnityEngine.AI.NavMesh.CalculatePath(s0.position, hit.position, UnityEngine.AI.NavMesh.AllAreas, path)
                || path.status != UnityEngine.AI.NavMeshPathStatus.PathComplete)
                bad.Add($"{m.kind} ({m.x}, {m.z}) недостижим по NavMesh: {path.status}");
        }
        return bad;
    }

    // Через отражение, чтобы скрипт компилировался и без пакета com.unity.ai.navigation.
    static string BakeNavMesh(GameObject root)
    {
        var type = AppDomain.CurrentDomain.GetAssemblies()
            .Select(a => a.GetType("Unity.AI.Navigation.NavMeshSurface")).FirstOrDefault(t => t != null);
        if (type == null) return "нет пакета AI Navigation - не пёк";
        var surf = root.AddComponent(type);
        var geomProp = type.GetProperty("useGeometry");
        if (geomProp != null) geomProp.SetValue(surf, Enum.Parse(geomProp.PropertyType, "PhysicsColliders"));
        var collectProp = type.GetProperty("collectObjects");
        if (collectProp != null) collectProp.SetValue(surf, Enum.Parse(collectProp.PropertyType, "Children"));
        type.GetMethod("BuildNavMesh")?.Invoke(surf, null);
        var data = type.GetProperty("navMeshData")?.GetValue(surf) as UnityEngine.Object;
        if (data != null)
        {
            var scenePath = root.scene.path;
            var dir = string.IsNullOrEmpty(scenePath) ? "Assets" : Path.ChangeExtension(scenePath, null);
            Directory.CreateDirectory(dir);
            var asset = $"{dir}/NavMesh-{root.name}.asset";
            AssetDatabase.DeleteAsset(asset);
            AssetDatabase.CreateAsset(data, asset);
        }
        var tri = UnityEngine.AI.NavMesh.CalculateTriangulation();
        return $"испечён, {tri.indices.Length / 3} треугольников";
    }
}
