// SfxEvent - один звук игры (событие карты звуков): варианты, группа микшера, разброс, лимиты.
// Навык game-audio-workflow, справка references/unity-mix.md. Создать: Assets > Create > Audio > Sfx Event.
using UnityEngine;
using UnityEngine.Audio;

[CreateAssetMenu(menuName = "Audio/Sfx Event", fileName = "sfx_")]
public sealed class SfxEvent : ScriptableObject
{
    [Tooltip("3-5 вариантов одного звука. Один вариант = пулемёт на вихре.")]
    public AudioClip[] clips;
    public AudioMixerGroup group;

    [Header("Громкость и разброс")]
    [Range(-40f, 6f)] public float volumeDb = 0f;
    [Range(0f, 6f)] public float volumeJitterDb = 1.5f;     // ± дБ
    [Range(0f, 3f)] public float pitchJitterSemitones = 1f; // ± полутона; удары 0.5-1, шаги и взмахи 1-2

    [Header("Лимиты толпы")]
    [Range(1, 32)] public int maxVoices = 4;                // одновременных копий этого события
    [Range(0f, 200f)] public float minIntervalMs = 30f;     // между запусками
    [Range(0, 256)] public int priority = 128;              // 0 - важнее всех (Unity)

    [Header("3D")]
    [Range(0f, 1f)] public float spatialBlend = 0.7f;       // изометрия: 0.5-0.8, интерфейс и музыка 0
    public float minDistance = 6f;
    public float maxDistance = 35f;

    [Header("Приглушение фона")]
    [Tooltip("Тяжёлый удар, финишер, ульта, фаза босса - включает снимок микшера Duck.")]
    public bool duckBackground;

    [System.NonSerialized] internal int lastIndex = -1;
    [System.NonSerialized] internal float lastTime = -999f;
}
