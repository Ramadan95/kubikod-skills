// Импорт модулей набора локации (location-kit): кладётся в Assets/<...>/Editor/.
// Работает только для моделей в папках, путь которых содержит "/Env/" (поменяй KitFolderMark под проект).
//  - дети "<имя>_COL" становятся столкновением: 1 коробка (12 треугольников) -> BoxCollider,
//    несколько коробок -> MeshCollider (не выпуклый, для статики); их рендер удаляется;
//  - Empty "SOCKET_*" остаются пустыми Transform (точки света, лута, эффектов);
//  - "_LOD0/_LOD1" Unity сам собирает в LODGroup;
//  - материалы не извлекаются автоматически: назначай свои M_* через Remap в импортёре.
using UnityEditor;
using UnityEngine;

public class KitModelPostprocessor : AssetPostprocessor
{
    const string KitFolderMark = "/Env/";

    void OnPreprocessModel()
    {
        if (!assetPath.Contains(KitFolderMark)) return;
        var mi = (ModelImporter)assetImporter;
        mi.globalScale = 1f;
        mi.useFileScale = true;
        mi.bakeAxisConversion = false;
        mi.importAnimation = false;
        mi.animationType = ModelImporterAnimationType.None;
        mi.importCameras = false;
        mi.importLights = false;
        mi.isReadable = false;
        mi.meshCompression = ModelImporterMeshCompression.Off;
        mi.addCollider = false;
        mi.generateSecondaryUV = true;        // UV2 для запечённого света
        mi.secondaryUVMarginMethod = ModelImporterSecondaryUVMarginMethod.Calculate;
        mi.secondaryUVMinLightmapResolution = 20f;
        mi.secondaryUVMinObjectScale = 1f;
    }

    void OnPostprocessModel(GameObject root)
    {
        if (!assetPath.Contains(KitFolderMark)) return;
        foreach (var mf in root.GetComponentsInChildren<MeshFilter>(true))
        {
            var go = mf.gameObject;
            if (!go.name.EndsWith("_COL")) continue;
            var mesh = mf.sharedMesh;
            if (mesh != null && mesh.triangles.Length / 3 == 12)
            {
                var bc = go.AddComponent<BoxCollider>();
                bc.center = mesh.bounds.center;
                bc.size = mesh.bounds.size;
            }
            else if (mesh != null)
            {
                var mc = go.AddComponent<MeshCollider>();
                mc.sharedMesh = mesh;
                mc.convex = false;
            }
            var mr = go.GetComponent<MeshRenderer>();
            if (mr) Object.DestroyImmediate(mr);
            Object.DestroyImmediate(mf);
        }
    }
}
