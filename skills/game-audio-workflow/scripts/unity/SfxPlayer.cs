// SfxPlayer - пул AudioSource и правила проигрывания событий карты звуков:
// вариант без повтора подряд, разброс высоты и громкости, лимит копий, минимальный интервал,
// приоритет с вытеснением, 3D в точке, приглушение фона (музыка и окружение) открытым параметром микшера.
// Навык game-audio-workflow, справка references/unity-mix.md.
// Время - Time.unscaledTime: остановка кадра (hitstop) не должна глушить звук попадания.
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Audio;

public sealed class SfxPlayer : MonoBehaviour
{
    public static SfxPlayer Instance { get; private set; }

    [Range(8, 64)] public int poolSize = 32;
    [Header("Приглушение фона (необязательно)")]
    [Tooltip("Микшер игры. В группе Bed (родитель Music и Ambience) громкость открыта (Expose) под именем duckParam.")]
    public AudioMixer mixer;
    public string duckParam = "BedDuck";
    public float duckDb = -6f, duckAttack = 0.02f, duckHold = 0.35f, duckRelease = 0.3f;
    // Не снимок (Snapshot): снимками переключаются состояния музыки (исследование / бой / босс),
    // и TransitionTo на приглушение сбросил бы их. Параметр живёт отдельно и идёт по unscaled time.

    /// Сколько запусков отклонено лимитами (для отчёта самопроверки).
    public int Rejected { get; private set; }
    public int Stolen { get; private set; }

    struct Voice { public AudioSource src; public SfxEvent ev; public float start; }
    Voice[] _voices;
    float _duckStart = -99f, _duckUntil = -99f, _duckDbNow;

    void Awake()
    {
        Instance = this;
        _voices = new Voice[poolSize];
        for (int i = 0; i < poolSize; i++)
        {
            var go = new GameObject("sfx_" + i);
            go.transform.SetParent(transform, false);
            var s = go.AddComponent<AudioSource>();
            s.playOnAwake = false;
            s.rolloffMode = AudioRolloffMode.Linear;  // изометрия: камера далеко и все враги на похожем расстоянии,
                                                      // логарифмическое затухание глушит экран неровно
            s.dopplerLevel = 0f;                      // в изометрии допплер только мешает
            _voices[i] = new Voice { src = s };
        }
    }

    public bool Play(SfxEvent e, Vector3 position, float volumeScale = 1f)
    {
        if (e == null || e.clips == null || e.clips.Length == 0) return false;
        float now = Time.unscaledTime;

        if ((now - e.lastTime) * 1000f < e.minIntervalMs) { Rejected++; return false; }

        // лимит копий: занятые голоса этого события
        int same = 0, oldestSame = -1;
        for (int i = 0; i < _voices.Length; i++)
        {
            if (_voices[i].ev != e || !_voices[i].src.isPlaying) continue;
            same++;
            if (oldestSame < 0 || _voices[i].start < _voices[oldestSame].start) oldestSame = i;
        }
        int slot;
        if (same >= e.maxVoices) { slot = oldestSame; Stolen++; }   // новый удар важнее хвоста старого
        else slot = FreeSlot(e.priority);
        if (slot < 0) { Rejected++; return false; }

        int idx = PickIndex(e);
        var v = _voices[slot];
        var s = v.src;
        s.Stop();
        s.clip = e.clips[idx];
        s.outputAudioMixerGroup = e.group;
        s.priority = e.priority;
        s.spatialBlend = e.spatialBlend;
        s.minDistance = e.minDistance;
        s.maxDistance = e.maxDistance;
        s.pitch = Mathf.Pow(2f, Random.Range(-e.pitchJitterSemitones, e.pitchJitterSemitones) / 12f);
        float db = e.volumeDb + Random.Range(-e.volumeJitterDb, e.volumeJitterDb);
        s.volume = Mathf.Clamp01(Mathf.Pow(10f, db / 20f) * volumeScale);
        s.transform.position = position;
        s.Play();

        _voices[slot] = new Voice { src = s, ev = e, start = now };
        e.lastIndex = idx;
        e.lastTime = now;
        AudioTap.Mark("sfx", e.name + ":" + idx);
        if (e.duckBackground) Duck();
        return true;
    }

    int PickIndex(SfxEvent e)
    {
        int n = e.clips.Length;
        if (n == 1) return 0;
        int idx = Random.Range(0, n - 1);        // n-1 вариантов кроме прошлого
        if (idx >= e.lastIndex && e.lastIndex >= 0) idx++;
        return idx;
    }

    int FreeSlot(int priority)
    {
        int worst = -1;
        for (int i = 0; i < _voices.Length; i++)
        {
            if (!_voices[i].src.isPlaying) return i;
            // вытесняем менее важный (больше число priority), из равных - самый старый
            if (_voices[i].src.priority > priority &&
                (worst < 0 || _voices[i].src.priority > _voices[worst].src.priority ||
                 (_voices[i].src.priority == _voices[worst].src.priority && _voices[i].start < _voices[worst].start)))
                worst = i;
        }
        if (worst >= 0) Stolen++;
        return worst;
    }

    public void Duck()
    {
        float now = Time.unscaledTime;
        if (now > _duckUntil + duckRelease) _duckStart = now;     // новое приглушение, иначе продлеваем
        _duckUntil = now + duckAttack + duckHold;
    }

    void Update()
    {
        if (mixer == null) return;
        float now = Time.unscaledTime, target;
        if (now < _duckStart + duckAttack) target = Mathf.Lerp(_duckDbNow, duckDb, (now - _duckStart) / duckAttack);
        else if (now <= _duckUntil) target = duckDb;
        else target = Mathf.Lerp(duckDb, 0f, Mathf.Clamp01((now - _duckUntil) / duckRelease));
        if (!Mathf.Approximately(target, _duckDbNow)) { _duckDbNow = target; mixer.SetFloat(duckParam, target); }
    }

    public int ActiveVoices()
    {
        int n = 0;
        foreach (var v in _voices) if (v.src.isPlaying) n++;
        return n;
    }
}
