// AudioTap - запись того, что слышит AudioListener, в WAV (float32) без вывода в колонки.
// Навык game-audio-workflow, справка references/self-check.md.
//
// Как работает: OnAudioFilterRead на объекте с AudioListener получает итоговый микс
// (после Audio Mixer и громкости слушателя), копирует его в очередь и, если muteOutput,
// обнуляет буфер - в колонки уходит тишина, автор за ПК ничего не слышит.
// Метки (AudioTap.Mark) пишутся в <wav>.markers.csv в секундах от начала WAV по часам звука
// (AudioSettings.dspTime) - по ним audio_check.py меряет задержку «событие -> звук».
//
// Запуск: AudioTap.Begin(path) из теста или по ключу командной строки `-audiotap <path.wav>`
// (вызвать AudioTap.TryFromCommandLine() в начале сцены). Остановка: AudioTap.End().
// Запись идёт только в реальном времени: Time.captureDeltaTime в этом прогоне не трогать.
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using UnityEngine;

[DisallowMultipleComponent]
public sealed class AudioTap : MonoBehaviour
{
    public static AudioTap Active { get; private set; }

    public bool muteOutput = true;

    string _wavPath;
    FileStream _fs;
    BinaryWriter _bw;
    int _channels;
    int _rate;
    long _frames;                       // записано кадров (сэмплов на канал)
    double _startDsp = -1;              // dspTime первого буфера
    readonly ConcurrentQueue<float[]> _queue = new ConcurrentQueue<float[]>();
    readonly List<string> _markers = new List<string>();
    volatile bool _recording;

    public static AudioTap Begin(string wavPath, bool muteOutput = true)
    {
        if (Active != null) End();
        var listener = FindFirstObjectByType<AudioListener>();
        if (listener == null) { Debug.LogError("[AudioTap] нет AudioListener в сцене"); return null; }
        var tap = listener.gameObject.AddComponent<AudioTap>();
        tap.muteOutput = muteOutput;
        tap.Open(wavPath);
        Active = tap;
        return tap;
    }

    public static void End()
    {
        if (Active == null) return;
        Active.Close();
        Destroy(Active);
        Active = null;
    }

    /// Метка события в секундах от начала записи (часы звука). arg - любой текст без запятых.
    public static void Mark(string name, string arg = "")
    {
        var a = Active;
        if (a == null || !a._recording || a._startDsp < 0) return;
        double t = AudioSettings.dspTime - a._startDsp;
        lock (a._markers)
            a._markers.Add(t.ToString("F5", CultureInfo.InvariantCulture) + "," + name + "," + arg
                           + "," + Time.frameCount.ToString(CultureInfo.InvariantCulture));
    }

    public static bool TryFromCommandLine()
    {
        var args = Environment.GetCommandLineArgs();
        for (int i = 0; i < args.Length - 1; i++)
            if (args[i] == "-audiotap") return Begin(args[i + 1]) != null;
        return false;
    }

    void Open(string path)
    {
        _wavPath = Path.GetFullPath(path);
        Directory.CreateDirectory(Path.GetDirectoryName(_wavPath));
        _rate = AudioSettings.outputSampleRate;
        _channels = AudioSettings.speakerMode == AudioSpeakerMode.Mono ? 1 : 2; // уточняется в первом буфере
        _fs = new FileStream(_wavPath, FileMode.Create, FileAccess.Write);
        _bw = new BinaryWriter(_fs);
        WriteHeader(0);
        _recording = true;
        Debug.Log($"[AudioTap] запись {_wavPath}, {_rate} Гц, DSP buffer {BufferInfo()}");
    }

    static string BufferInfo()
    {
        AudioSettings.GetDSPBufferSize(out int len, out int num);
        return $"{len}x{num}";
    }

    void OnAudioFilterRead(float[] data, int channels)
    {
        if (!_recording) return;
        if (_startDsp < 0) { _startDsp = AudioSettings.dspTime; _channels = channels; }
        var copy = new float[data.Length];
        Array.Copy(data, copy, data.Length);
        _queue.Enqueue(copy);
        if (muteOutput) Array.Clear(data, 0, data.Length);
    }

    void Update() => Drain();

    void Drain()
    {
        if (_bw == null) return;
        while (_queue.TryDequeue(out var buf))
        {
            for (int i = 0; i < buf.Length; i++) _bw.Write(buf[i]);
            _frames += buf.Length / Math.Max(1, _channels);
        }
    }

    void Close()
    {
        _recording = false;
        Drain();
        if (_bw == null) return;
        _bw.Flush();
        _fs.Seek(0, SeekOrigin.Begin);
        WriteHeader(_frames);
        _bw.Close();
        _bw = null; _fs = null;
        var sb = new StringBuilder("t_s,name,arg,frame\n");
        lock (_markers) foreach (var m in _markers) sb.Append(m).Append('\n');
        File.WriteAllText(_wavPath + ".markers.csv", sb.ToString());
        Debug.Log($"[AudioTap] готово: {_frames} кадров ({_frames / (double)_rate:F2} с), меток {_markers.Count}");
    }

    void WriteHeader(long frames)
    {
        int ch = _channels, bits = 32;
        long dataBytes = frames * ch * 4;
        _bw.Write(Encoding.ASCII.GetBytes("RIFF"));
        _bw.Write((int)(36 + dataBytes));
        _bw.Write(Encoding.ASCII.GetBytes("WAVEfmt "));
        _bw.Write(16);
        _bw.Write((short)3);                 // IEEE float
        _bw.Write((short)ch);
        _bw.Write(_rate);
        _bw.Write(_rate * ch * bits / 8);
        _bw.Write((short)(ch * bits / 8));
        _bw.Write((short)bits);
        _bw.Write(Encoding.ASCII.GetBytes("data"));
        _bw.Write((int)dataBytes);
    }

    void OnDestroy() { if (Active == this) { Close(); Active = null; } }
    void OnApplicationQuit() { if (Active == this) End(); }
}
