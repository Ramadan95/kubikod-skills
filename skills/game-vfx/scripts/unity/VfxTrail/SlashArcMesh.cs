// SlashArcMesh - меш дуги удара (сектор кольца) для эффекта «взмах топора».
// UV.x - вдоль дуги от хвоста (0) к голове (1), UV.y - от внутреннего радиуса (0) к внешнему (1):
// под эту развёртку нарисована маска slash_arc.png из make_fx_textures.py.
// Дуга строится в плоскости XZ объекта, голова - в сторону +угла. Наклон плоскости удара и направление
// (слева направо или наоборот) - поворотом и масштабом объекта (scale.x = -1 зеркалит взмах).
// Меш строится один раз на тип удара и делится всеми экземплярами (пул), не на каждый удар.
using UnityEngine;

namespace VfxTools
{
    public static class SlashArcMesh
    {
        /// <param name="angleDeg">раствор дуги, 90-200° (серия - 120-160, вихрь - 360)</param>
        /// <param name="innerRadius">внутренний радиус, м (≈ от плеча до основания лезвия)</param>
        /// <param name="outerRadius">внешний радиус, м (≈ досягаемость удара + 10-20%)</param>
        /// <param name="segments">сегментов по дуге: 24-48 (меньше - видна ломаная на крупном плане)</param>
        /// <param name="flare">насколько голова шире хвоста: 0 - одинаково, 0.5 - хвост на 50% уже</param>
        public static Mesh Build(float angleDeg = 150f, float innerRadius = 0.7f, float outerRadius = 1.8f, int segments = 32, float flare = 0.4f)
        {
            var verts = new Vector3[(segments + 1) * 2];
            var uvs = new Vector2[verts.Length];
            var tris = new int[segments * 6];
            float a0 = -angleDeg * 0.5f * Mathf.Deg2Rad, a1 = angleDeg * 0.5f * Mathf.Deg2Rad;
            for (int i = 0; i <= segments; i++)
            {
                float u = (float)i / segments;
                float a = Mathf.Lerp(a0, a1, u);
                float width = (outerRadius - innerRadius) * Mathf.Lerp(1f - flare, 1f, u);
                float rIn = outerRadius - width;
                var dir = new Vector3(Mathf.Sin(a), 0f, Mathf.Cos(a));
                verts[i * 2] = dir * rIn;
                verts[i * 2 + 1] = dir * outerRadius;
                uvs[i * 2] = new Vector2(u, 0f);
                uvs[i * 2 + 1] = new Vector2(u, 1f);
            }
            for (int i = 0; i < segments; i++)
            {
                int v = i * 2, t = i * 6;
                tris[t] = v; tris[t + 1] = v + 1; tris[t + 2] = v + 2;
                tris[t + 3] = v + 2; tris[t + 4] = v + 1; tris[t + 5] = v + 3;
            }
            var m = new Mesh { name = $"SlashArc_{angleDeg:0}" };
            m.vertices = verts; m.uv = uvs; m.triangles = tris;
            m.RecalculateNormals(); m.RecalculateBounds();
            return m;
        }
    }
}
