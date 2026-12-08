// Готовый шрифт TextMeshPro с кириллицей из TTF/OTF - в batchmode, без окна (навык game-ui-workflow).
// Положить в Assets/Editor/. Запуск:
//   Unity.exe -batchmode -nographics -quit -projectPath <проект> -executeMethod UiFontBake.Bake
//             -fontSrc Assets/Fonts/PTSans-Bold.ttf -fontDst "Assets/Fonts/PTSans-Bold SDF.asset" [-fontSize 64] [-fontAtlas 2048]
//             -logFile <лог>
// Атлас статический: все буквы (ASCII, кириллица с Ё/ё, «»—–№…₽) запечены заранее, в игре ничего не догружается
// и ничего не берётся из запасного LiberationSans. Проверено 08.12.2026 на Unity 6000.3.23f1: PT Sans Bold, 173 знака, 1 атлас 2048.
using System;
using System.Linq;
using TMPro;
using UnityEditor;
using UnityEngine;
using UnityEngine.TextCore.LowLevel;

public static class UiFontBake
{
    public const string Charset =
        " !\"#$%&'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`abcdefghijklmnopqrstuvwxyz{|}~" +
        "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯабвгдеёжзийклмнопрстуфхцчшщъыьэюя" +
        "«»—–№…×·°±₽€";

    static string Arg(string name, string def = null)
    {
        var a = Environment.GetCommandLineArgs();
        int i = Array.IndexOf(a, name);
        return i >= 0 && i + 1 < a.Length ? a[i + 1] : def;
    }

    public static void Bake()
    {
        string src = Arg("-fontSrc"), dst = Arg("-fontDst");
        int size = int.Parse(Arg("-fontSize", "64")), atlas = int.Parse(Arg("-fontAtlas", "2048"));
        var font = AssetDatabase.LoadAssetAtPath<Font>(src);
        if (font == null) { Debug.LogError("UIFONT нет шрифта " + src); EditorApplication.Exit(1); return; }

        var fa = TMP_FontAsset.CreateFontAsset(font, size, Mathf.Max(4, size / 10), GlyphRenderMode.SDFAA, atlas, atlas,
                                               AtlasPopulationMode.Dynamic, true);
        fa.name = System.IO.Path.GetFileNameWithoutExtension(dst);
        fa.TryAddCharacters(Charset, out string missing);
        fa.atlasPopulationMode = AtlasPopulationMode.Static;

        AssetDatabase.DeleteAsset(dst);
        AssetDatabase.CreateAsset(fa, dst);
        for (int i = 0; i < fa.atlasTextures.Length; i++)
        {
            var t = fa.atlasTextures[i];
            if (t == null) continue;
            t.name = fa.name + " Atlas" + (i > 0 ? " " + i : "");
            AssetDatabase.AddObjectToAsset(t, fa);
        }
        fa.material.name = fa.name + " Material";
        AssetDatabase.AddObjectToAsset(fa.material, fa);
        EditorUtility.SetDirty(fa);
        AssetDatabase.SaveAssets();
        AssetDatabase.Refresh();
        Debug.Log($"UIFONT {dst} glyphs={fa.characterTable.Count} atlases={fa.atlasTextures.Count(t => t != null)} missing=[{missing}]");
    }
}
