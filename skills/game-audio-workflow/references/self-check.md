# Самопроверка звука и приёмка

Исполнитель звук не слышит. Поэтому звук проверяется **файлом**: записать или собрать дорожку боя и мерить числами (громкость, пики, срез, тишина, спектр, задержка от события), смотреть волну и спектр картинкой, а на слух решает автор по короткой пробе.

Тесты игры - всегда `-batchmode -nosound -nomusic`. Исключение одно: прогон записи звука ниже - он без `-nosound`, но `AudioTap` глушит колонки (в них уходят нули), окно не открывается.

## Два пути получить дорожку

| | A. Запись из Unity (`AudioTap`) | B. Сборка по логу боя (`mix_from_log.py`) |
|---|---|---|
| что слышно | настоящий микс игры: микшер, 3D, лимиты, снимки, Compressor | карта звуков по правилам `SfxPlayer`, без 3D и эффектов микшера |
| время | только реальное: `Time.captureDeltaTime` не трогать, ускорять нельзя | любое: из лога ускоренного бота |
| для чего | числа приёмки (LUFS, пики, задержка, голоса) | быстрые итерации карты звуков; дорожка под видео, снятое с фиксированным шагом |
| чем | PlayMode-тест или сборка с `-audiotap out/fight.wav` | `py -I scripts/mix_from_log.py --log ... --map ... --out ...` |

Оба пути - для одного и того же боя (сцена, сид, маршрут бота из game-combat). Сверка: интегральная громкость A и B расходится не больше чем на 2 LU; если больше - в карте `sound_map.json` не те уровни групп, править карту по игре.

### A. Запись из Unity

1. Скопировать `scripts/unity/AudioTap.cs` в проект (рядом с `SfxPlayer`). В `SfxPlayer.Play` уже стоит `AudioTap.Mark("sfx", ...)`; в бою в кадр попадания добавить `AudioTap.Mark("hit", swingId)` (без активной записи вызов ничего не делает).
2. PlayMode-тест по образцу `scripts/unity/examples/AudioTapLabTest.cs.txt`: игровая сцена, бот боя, `AudioTap.Begin(path)` → бой 20-60 с реального времени (`WaitForSecondsRealtime`) → `AudioTap.End()`.
3. Запуск **без** `-nosound`, без окна:
   ```powershell
   & $Unity -batchmode -nographics -projectPath $Proj -runTests -testPlatform PlayMode `
     -testFilter AudioFight -testResults "$Out\results.xml" -logFile "$Out\unity_audio.log"
   ```
   или сборкой: `Game.exe -batchmode -nographics -scenario packs -seed 7 -audiotap "$Out\fight.wav"` (в начале сцены `AudioTap.TryFromCommandLine()`). Таймаут: длина боя + 60 с; если лог 15 с не растёт - остановить и разбирать.
4. Результат: `fight.wav` (float32, 48 кГц, стерео) и `fight.wav.markers.csv` (`t_s,name,arg,frame` - секунды от начала WAV по часам звука).

Проверено 08.12.2026 (Unity 6000.3.23f1, editor batchmode `-nographics`, PlayMode-тест): `OnAudioFilterRead` на слушателе вызывается, WAV пишется, колонки молчат; 12 из 12 ударов в пределах кадра. Сборка с `-audiotap` в batchmode **не проверялась** - кто проверит первым, пусть запишет сюда.

### B. Дорожка по логу

Лог боя - JSONL из game-combat ([формат](../../game-combat/references/acceptance.md)). Время по умолчанию `t` (`Time.timeAsDouble`) - **игровое**: в остановке кадра оно идёт медленнее, и за бой дорожка уезжает от видео на сумму всех остановок (50-120 мс за удар). Поэтому в запись лога добавить поле `rt` = `Time.unscaledTimeAsDouble` (одна строка в логгере проекта) и собирать с `--time-key rt`. Видео, снятое с фиксированным шагом (`captureDeltaTime`), идёт по unscaled-времени - дорожка с `rt` ложится на него без сдвига.

```powershell
py -I scripts\mix_from_log.py --log "$Out\packs_s7.jsonl" --map Assets\Audio\sound_map.json --out "$Out\mix_on.wav" --time-key rt
py -I scripts\mix_from_log.py ... --out "$Out\mix_off.wav" --mute hit,swing      # «без» для сравнения
```

Печатает: сколько сыграно, отклонено интервалом, вытеснено лимитом, повторов подряд (нужно 0), наибольшее число голосов, сжатие ограничителя. Рядом `mix_on.cues.csv` (какой файл, высота, громкость на каждое событие) и `mix_on.wav.markers.csv`.

Формат `sound_map.json`:

```json
{
  "root": ".",
  "master_gain_db": 0,
  "master_limit_db": -2.0,
  "duck": {"db": -6, "attack_ms": 20, "hold_ms": 350, "release_ms": 300, "groups": ["music", "ambience"]},
  "beds": [
    {"group": "music", "file": "Music/combat_01.ogg", "gain_db": -10, "loop": true},
    {"group": "ambience", "file": "Amb/ruins_wind.wav", "gain_db": -14, "loop": true}
  ],
  "sounds": {
    "axe_flesh": {"files": ["Sfx/axe_flesh_01.wav", "Sfx/axe_flesh_02.wav", "Sfx/axe_flesh_03.wav", "Sfx/axe_flesh_04.wav"],
                  "gain_db": -4, "pitch_st": 1.0, "vol_jitter_db": 1.5, "max_voices": 4, "min_interval_ms": 30, "group": "sfx"},
    "axe_crit":  {"files": ["Sfx/axe_crit_01.wav", "Sfx/axe_crit_02.wav"], "gain_db": -6, "pitch_st": 0.5,
                  "max_voices": 2, "min_interval_ms": 60, "group": "sfx", "duck": true}
  },
  "rules": [
    {"ev": "hit", "if": {"src": "hero", "crit": true}, "play": ["axe_flesh", "axe_crit"]},
    {"ev": "hit", "if": {"src": "hero", "tick": true}, "play": ["whirl_tick"]},
    {"ev": "hit", "if": {"src": "hero"}, "play": ["axe_flesh"]},
    {"ev": "swing", "if": {"src": "hero"}, "play": ["axe_swing"]},
    {"ev": "enemy_attack_start", "if": {"kind": ["heavy"]}, "play": ["brute_telegraph"]},
    {"ev": "kill", "if": {"role": "boss"}, "play": ["boss_death"]}
  ]
}
```

Правила идут сверху вниз, срабатывает первое подходящее (`"stop": false` - идти дальше). В `if`: равенство, список допустимых значений, строки `">=100"` / `"<=0.5"` для чисел. `root` - папка звуков относительно карты. `master_limit_db` -2: при -1.5 и жёсткой отсечке межотсчётные пики дали +0.8 dBTP (замер 08.12) - держать -2.

## Замеры: `audio_check.py`

```powershell
py -I scripts\audio_check.py measure "$Out\fight.wav" --kind fight --markers "$Out\fight.wav.markers.csv" --event hit --compare "$Out\fight_off.wav"
py -I scripts\audio_check.py measure Assets\Audio\Sfx\axe_flesh_01.wav --kind sfx
py -I scripts\audio_check.py inventory Assets\Audio\sounds.csv
```

| Проверка | Порог (`--kind fight`) | Провал значит |
|---|---|---|
| `no_clipping` | 0 отсчётов ≥ 0.999 | слои сложились без запаса, нет Compressor на Master |
| `true_peak` | ≤ -1 dBTP | то же; после сжатия YouTube будет хрип |
| `loudness` | -20…-14 LUFS (`explore` -26…-18) | весь микс тихий/громкий - двигать Master, не группы |
| `silence_share` | ≤ 10% окон 100 мс тише -60 dBFS | музыка или окружение не играет, звук обрывается |
| `sync` | медиана ≤ 17 мс, 90% событий в 1 кадр | звук из корутины / по таймеру / DSP buffer 1024 / тишина в начале файла |
| `events_have_sound` | ≥ 95% меток `hit` со звуком | звук не на всех попаданиях (лимит слишком строгий, нет правила) |
| `compare` | «с» громче «без» в момент удара на ≥ 6 дБ (хорошо ≥ 10) | удар тонет в музыке |
| `bands` (WARN) | < 75% энергии ниже 250 Гц, < 25% выше 6 кГц | гул (низ на каждом ударе) / резкость |
| `sfx`: тишина в начале / конце | ≤ 10 / ≤ 60 мс | не обрезан файл - звук опаздывает или занимает голос впустую |

Метки, ближе 30 мс друг к другу (тик вихря по 3 целям), считаются одним событием. Итог - `AUDIO GATE PASS/FAIL` и `<файл>.audio_report.json`.

## Картинки: волна и спектр

```powershell
ffmpeg -v error -y -i "$Out\fight.wav" -filter_complex "showwavespic=s=2400x300:split_channels=1:scale=sqrt" -frames:v 1 "$Out\wave.png"
ffmpeg -v error -y -i "$Out\fight.wav" -lavfi "showspectrumpic=s=2400x600:legend=1:scale=log" "$Out\spectrum.png"
ffmpeg -v error -y -ss 4.5 -t 1.5 -i "$Out\fight.wav" -filter_complex "showwavespic=s=1600x300:scale=sqrt" -frames:v 1 "$Out\wave_finisher.png"
```

Открыть картинки самому (Read): удары - отдельные острые пики, а не сплошная стена; финишер выше обычных; низ (спектр внизу) не залит сплошняком; нет «полок» срезанных пиков; у телеграфа видно нарастание к удару.

## Сравнение «без / с» и проба для автора

1. Видео боя с игровой камеры (game-vfx `VfxCapture`, game-build-check) с фиксированным шагом и лог того же прогона с `rt`.
2. Две дорожки B: `mix_off.wav` (`--mute hit,swing`) и `mix_on.wav`. Склейка 15-30 с:
   ```powershell
   ffmpeg -i video.mp4 -i mix_on.wav -map 0:v -map 1:a -c:v copy -c:a aac -b:a 256k -shortest probe_on.mp4
   ```
   и такая же `probe_off.mp4`; финишер замедленно ×0.25 - только картинка, звук для замедления не растягивать.
3. Автору - две пробы рядом и одна строка: что поменялось, числа (`compare`, LUFS), «на слух проверка за вами». Правило: звук только на события в кадре - на склейках пробы звуков нет.

## Приёмка

Принимает координатор по файлам и числам, на слух - автор:

1. **Запись боя со звуком отдельным прогоном** (путь A: сборка или PlayMode-тест с `AudioTap`, не тестовый прогон бота с `-nosound`): `AUDIO GATE PASS` с `--kind fight` и `--markers`; для сцены исследования - `--kind explore`.
2. **Числа громкости** в отчёте: LUFS, TP, LRA, доля тишины, полосы, `sync` (медиана, p90, доля в кадре), `compare`; сжатие Compressor на Master ≤ 3 дБ (по B: `limiter_max_gr_db`).
3. **Дорожка B того же боя** сходится с A по LUFS в пределах 2 LU; в `mix_from_log` `repeat_in_row` = 0.
4. **Опись** `sounds.csv`: `INVENTORY PASS`, строки CC BY для титров и описания видео выписаны в отчёт; NC-звуки перечислены как «заменить до Steam».
5. **Пробы «без / с»** (видео со звуком) отданы автору; его «ок / не ок» - в отчёт.
6. Картинки `wave.png`, `spectrum.png`, `wave_finisher.png` приложены.

Числа обязаны пройти, но не заменяют ухо: «звук пластиковый», «удар не тот материал», «музыка не к месту» ловит только автор.
