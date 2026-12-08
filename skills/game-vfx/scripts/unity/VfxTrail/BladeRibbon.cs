// BladeRibbon - лента следа оружия между двумя гнёздами (основание и конец лезвия).
// Почему не TrailRenderer: тот тянет след за одной точкой; лента от двух гнёзд даёт полосу ширины лезвия,
// которая поворачивается вместе с ним, и сглаживается сплайном между кадрами (быстрый взмах при 30-60 к/с
// иначе выглядит ломаной из 3-4 отрезков).
// Включать только на активные кадры удара: Begin() за 1-2 кадра до HitOn, End() на HitOff (события game-combat).
// ResetTrail() - при телепорте, рывке через полэкрана и возврате в пул, чтобы след не протянулся через сцену.
using System.Collections.Generic;
using UnityEngine;

namespace VfxTools
{
    [DefaultExecutionOrder(31000)] // после Animator и IK, до VfxCapture
    public sealed class BladeRibbon : MonoBehaviour
    {
        public Transform baseSocket;
        public Transform tipSocket;
        public Material material;               // Unlit Transparent Additive; UV.x - возраст (0 новый, 1 старый), UV.y - от основания к концу
        public float lifetime = 0.14f;          // сколько живёт каждый кусок ленты, с игрового времени
        [Range(1, 8)] public int subdivisions = 4;
        public Gradient colorOverAge = DefaultGradient();
        public int layer = -1;                  // слой VFX; -1 - слой этого объекта

        struct Sample { public Vector3 a, b; public float t; }
        readonly List<Sample> samples = new List<Sample>(64);
        readonly List<Vector3> verts = new List<Vector3>(512);
        readonly List<Vector2> uvs = new List<Vector2>(512);
        readonly List<Color> cols = new List<Color>(512);
        readonly List<int> tris = new List<int>(1024);
        Mesh mesh;
        GameObject holder;
        bool emitting;

        public bool Emitting => emitting;
        public void Begin() { if (!emitting) samples.Clear(); emitting = true; }
        public void End() => emitting = false;
        public void ResetTrail() { samples.Clear(); if (mesh != null) mesh.Clear(); }

        static Gradient DefaultGradient()
        {
            var g = new Gradient();
            g.SetKeys(
                new[] { new GradientColorKey(Color.white, 0f), new GradientColorKey(new Color(1f, 0.55f, 0.2f), 0.35f), new GradientColorKey(new Color(0.6f, 0.1f, 0.05f), 1f) },
                new[] { new GradientAlphaKey(1f, 0f), new GradientAlphaKey(0.7f, 0.3f), new GradientAlphaKey(0f, 1f) });
            return g;
        }

        void Awake()
        {
            mesh = new Mesh { name = "BladeRibbon" };
            mesh.MarkDynamic();
            holder = new GameObject(name + "_Ribbon"); // мировые координаты: не дочерний объект
            holder.layer = layer >= 0 ? layer : gameObject.layer;
            holder.AddComponent<MeshFilter>().sharedMesh = mesh;
            var mr = holder.AddComponent<MeshRenderer>();
            mr.sharedMaterial = material;
            mr.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
            mr.receiveShadows = false;
        }

        void OnDisable() => ResetTrail();
        void OnDestroy() { if (holder != null) Destroy(holder); if (mesh != null) Destroy(mesh); }

        void LateUpdate()
        {
            float now = Time.time;
            if (emitting && baseSocket != null && tipSocket != null)
            {
                var s = new Sample { a = baseSocket.position, b = tipSocket.position, t = now };
                if (samples.Count == 0 || now > samples[samples.Count - 1].t) samples.Add(s);
                else samples[samples.Count - 1] = s; // остановка кадра: время стоит, точку обновляем
            }
            int drop = 0;
            while (drop < samples.Count && now - samples[drop].t > lifetime) drop++;
            if (drop > 0) samples.RemoveRange(0, drop);
            Build(now);
        }

        static Vector3 CatmullRom(Vector3 p0, Vector3 p1, Vector3 p2, Vector3 p3, float u)
        {
            float u2 = u * u, u3 = u2 * u;
            return 0.5f * (2f * p1 + (p2 - p0) * u + (2f * p0 - 5f * p1 + 4f * p2 - p3) * u2 + (3f * p1 - p0 - 3f * p2 + p3) * u3);
        }

        void Build(float now)
        {
            mesh.Clear();
            if (samples.Count < 2) return;
            verts.Clear(); uvs.Clear(); cols.Clear(); tris.Clear();
            int n = samples.Count;
            for (int i = 0; i < n - 1; i++)
            {
                var s0 = samples[Mathf.Max(i - 1, 0)]; var s1 = samples[i];
                var s2 = samples[i + 1]; var s3 = samples[Mathf.Min(i + 2, n - 1)];
                int steps = (i == n - 2) ? subdivisions + 1 : subdivisions; // последний отрезок - с конечной точкой
                for (int k = 0; k < steps; k++)
                {
                    float u = (float)k / subdivisions;
                    var a = CatmullRom(s0.a, s1.a, s2.a, s3.a, u);
                    var b = CatmullRom(s0.b, s1.b, s2.b, s3.b, u);
                    float t = Mathf.Lerp(s1.t, s2.t, u);
                    float age = Mathf.Clamp01((now - t) / lifetime);
                    var c = colorOverAge.Evaluate(age);
                    verts.Add(a); verts.Add(b);
                    uvs.Add(new Vector2(age, 0f)); uvs.Add(new Vector2(age, 1f));
                    cols.Add(c); cols.Add(c);
                }
            }
            for (int v = 0; v + 3 < verts.Count; v += 2)
            {
                tris.Add(v); tris.Add(v + 1); tris.Add(v + 2);
                tris.Add(v + 2); tris.Add(v + 1); tris.Add(v + 3);
            }
            mesh.SetVertices(verts); mesh.SetUVs(0, uvs); mesh.SetColors(cols); mesh.SetTriangles(tris, 0);
            mesh.RecalculateBounds();
        }
    }
}
