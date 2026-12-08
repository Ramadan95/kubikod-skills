# Съёмка эффектов без окна и разбор

Исполнитель (ИИ-агент) делает игру кодом и не видит её вживую. Поэтому каждый эффект проверяется так: PlayMode-тест в batchmode разыгрывает действие на игровой сцене → `VfxCapture` пишет кадры → `vfx_review.py` считает числа и собирает листы и видео → исполнитель **сам смотрит листы** (Read картинки) и чинит.

Проверено 08.12.2026: Unity 6000.3.23f1, URP 17.3.0, Windows, batchmode без `-nographics`, PlayMode-тест - `Camera.Render()` в RenderTexture работает, окно не открывается, Bloom и ACES в кадре есть. Прогон 192 кадров 640×360 с 4 проходами - около 17 с вместе с запуском Unity. Не проверено: съёмка в dev-сборке через `VfxCapture.TryFromCommandLine` (`-vfxShot DIR -vfxSlow 4 ...`) - основной путь - PlayMode-тест; кто первым проверит сборку, запишет результат сюда.

## Что в навыке

| Файл | Что делает |
|---|---|
| `scripts/unity/VfxCapture/VfxCapture.cs` + `.asmdef` | съёмка: кадры `on/`, `off/`, `hero/`, `overdraw/`, `frames.csv`, `meta.json` |
| `scripts/unity/VfxTrail/` | `BladeRibbon` (лента следа), `SlashArcMesh` (меш дуги) - это код игры, не проверки |
| `scripts/unity/examples/VfxLabTest.cs.txt` | проверенный пример: искры удара + плохой случай (шар закрывает героя → FAIL) |
| `scripts/unity/examples/VfxSwingTest.cs.txt` | проверенный пример: взмах топора лентой и дугой |
| `scripts/vfx_review.py` | разбор съёмки: `VFX GATE PASS/FAIL`, листы, видео, `report.json` |
| `scripts/make_fx_textures.py` | базовые текстуры эффектов (не для проверки, для работы) |

## Установка в проект

1. Скопировать `scripts/unity/VfxCapture/` в `Assets/Dev/VfxCapture/`, `scripts/unity/VfxTrail/` - в `Assets/Scripts/VfxTrail/` (или куда принято в проекте).
2. Project Settings → Tags and Layers: слои `VFX` и `Hero`. Все эффекты (частицы, меши, ленты, свет эффектов, декали) - на `VFX`; герой и его оружие - на `Hero`. Слой - обязательная часть префаба эффекта, не «потом».
3. Тестовая сборка `Assets/Tests/PlayMode/VfxShots.asmdef`: ссылки `UnityEngine.TestRunner`, `UnityEditor.TestRunner`, `VfxCapture`, `VfxTrail`, `Unity.RenderPipelines.Universal.Runtime`, `Unity.RenderPipelines.Core.Runtime`, сборки игры (если у игры asmdef), `overrideReferences: true`, `precompiledReferences: ["nunit.framework.dll"]`, `defineConstraints: ["UNITY_INCLUDE_TESTS"]` - образец `scripts/unity/examples/VfxLabTests.asmdef.txt`. Если код игры лежит в Assembly-CSharp без asmdef - тест его не видит: завести asmdef игре (правильнее) или вызывать действие через `SendMessage`/поиск компонента по имени типа.

## Сценарий съёмки (шаблон)

```csharp
using System.Collections;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using VfxTools;

public class VfxShots
{
    static string Out(string name) =>
        System.IO.Path.Combine(System.Environment.GetEnvironmentVariable("VFX_OUT") ?? "VfxShots", name);

    [UnityTest]
    public IEnumerator Combo1_Slash()
    {
        yield return SceneManager.LoadSceneAsync("Arena_VfxLab");   // сцена в Build Settings: игровой свет, пол, Volume
        var hero = Object.FindFirstObjectByType<HeroController>();     // классы игры - свои
        var enemy = Object.FindFirstObjectByType<EnemyHealth>();
        enemy.transform.position = hero.transform.position + hero.transform.forward * 1.2f;
        yield return null;

        var cap = VfxCapture.Begin(Camera.main, new VfxCapture.Settings {
            outDir = Out("combo1_slash"), width = 1280, height = 720,
            slow = 4, seconds = 1.2f,                                 // 0.25x; seconds - игрового времени
            vfxLayers = LayerMask.GetMask("VFX"), heroLayers = LayerMask.GetMask("Hero"),
        });
        yield return new WaitForSeconds(0.1f);                        // кадры «до» действия
        hero.DebugAttack(0);                                          // запуск действия кодом игры, как кнопкой
        while (!cap.Done) yield return null;
    }
}
```

- Сцена-лаборатория `Arena_VfxLab` - копия куска настоящего уровня (пол, свет, Volume, туман, камера с теми же настройками), не серый куб. Кроме неё обязательно один прогон на настоящем уровне.
- Камера - игровая (Cinemachine или своя), тот же зум, что в игре. Крупный план можно добавить вторым прогоном, но приёмка - по игровой.
- Время удара для `--impact`: записать в лог игровое время события (`Debug.Log($"HIT {Time.time - t0}")` в обработчике `HitOn`) или взять из таблицы кадров удара (кадр `HitOn` / fps клипа) + 0.1 с ожидания.
- Остановка кадра работает и в съёмке (`Time.captureDeltaTime` × `timeScale`): hitstop виден как застывшие кадры.

## Запуск без окна и звука

```powershell
$U = "C:/Program Files/Unity/Hub/Editor/6000.3.23f1/Editor/Unity.exe"
$env:VFX_OUT = "D:/work/vfx_shots/2026-12-08"
& $U -batchmode -projectPath "<проект>" -runTests -testPlatform PlayMode -testFilter VfxShots `
     -testResults "$env:VFX_OUT/results.xml" -logFile "$env:VFX_OUT/unity.log"
```

- **Без `-nographics`** - иначе рендера нет и кадры чёрные. Окно при этом не открывается.
- **Без `-quit`** вместе с `-runTests` - Unity выйдет сам.
- Звук: `VfxCapture` ставит `AudioListener.volume = 0`; дополнительно игра не должна играть звук в тестах (общее правило проекта).
- Редактор с этим проектом не должен быть открыт - batchmode не запустится на занятом проекте. Если автор работает в редакторе - сделать копию проекта для съёмки или ждать.
- Успех в логе: строка `VFXCAPTURE DONE <папка> frames=N` на каждую съёмку, `result="Passed"` в results.xml.

## Разбор

```powershell
python "<навык>/scripts/vfx_review.py" "$env:VFX_OUT/combo1_slash" --kind slash --impact 0.25 --expect-end 0.75
```

`--kind`: `hit`, `slash`, `skill`, `ult`, `boss`, `aura`, `loot`, `death` - выбирает пороги ([бюджет](readability-budget.md#бюджет)). `--impact` - игровое время события от начала съёмки; `--expect-end` - когда эффект обязан погаснуть.

Проверки (FAIL - чинить обязательно, WARN - объяснить в отчёте или чинить):

| Число в отчёте | Что значит | Порог |
|---|---|---|
| нет `live` кадров | ON и OFF совпадают: эффект не на слое VFX или не запустился | FAIL |
| `impact_offset` | эффект набрал силу через N мс от события | FAIL при > ±40 мс |
| пик позже 150 мс после удара (`peak_energy_t`) | удар «разгорается», нет резкого пика | WARN у hit/slash |
| `peak_cov` | доля экрана в пике | FAIL выше предела kind |
| `hero_hidden_s` | сколько подряд >40% пикселей героя под эффектом | FAIL выше 0.1 с (ult 0.25) |
| `min_hero_outline` | доля контура героя, отличимая от фона, к «без эффекта» | WARN < 50% дольше 0.1 с |
| `median_lift` | средний сдвиг яркости под эффектом | WARN при |lift| < 0.06 |
| `max_env_bright` | доля почти белого экрана без эффекта | WARN > 2% (окружение спорит) |
| `max_fill`, `max_od4`, `max_layers` | перерисовка прозрачного слоями эффектов | FAIL `max_fill` выше предела, WARN `max_od4` |
| `max_particles`, `max_lights` | частицы (Shuriken + VFX Graph), свет эффектов | WARN выше ориентира |
| хвост после `--expect-end` + 0.1 с | эффект не погас | FAIL |

Выход в папке съёмки:
- `sheet.jpg` - 8 моментов от начала эффекта до конца (пик включён): ряд OFF, ряд ON, ряд «где эффект» (пурпур) с контуром героя (бирюза); над столбцом - номер кадра, игровое время, доля экрана, доля героя под эффектом.
- `sheet_zoom.jpg` - то же, обрезано вокруг эффекта и героя.
- `on.mp4` - запись в замедлении (slow=4 → 0.25x), `off_on.mp4` - «без / с» рядом кадр в кадр.
- `metrics.csv` - всё по кадрам; `report.json` - итог.

## Как смотреть листы (обязательно глазами)

Открыть `sheet_zoom.jpg`, потом `sheet.jpg`, и ответить письменно в отчёте:
1. В столбце пика: понятно ли по одному кадру, куда и по какой площади удар? (нет → форма ядра).
2. Есть ли белое ядро и цветной край, или эффект однотонный? (однотонный → градиент, HDR).
3. Слои гаснут по очереди (вспышка → ядро → искры → дым) или все разом? (разом → разнести время).
4. Видно ли героя во всех столбцах? Его цвет и силуэт? (нет → эффект ниже к земле, краем, меньше альфа).
5. Затухание - растворение с чёткой кромкой или мутное пятно? (мутное → растворение вместо альфы).
6. Квадраты, обрезанные края спрайтов, резкая линия о пол? (нет текстуры / нет мягких частиц).
7. Сравнение с эталоном стиля (лист принятого эффекта из `LIBRARY.md`) - тот же язык формы и цвета?

`off_on.mp4` смотреть по кадрам нечем - для глаз хватает листов; видео идут координатору и автору.

## Запись для приёмки

Замедленные листы и `on.mp4` - самопроверка. Приёмка автором - по записи настоящего боя с игровой камеры 2560×1440 60 к/с отдельной сборкой ([game-build-check](../../game-build-check/SKILL.md)) и по паре записей `-vfx off` / `-vfx on` одного боя с тем же сидом (тумблер - [порядок работы](workflow.md#контракт-подключения)).

## Если что-то не так

| Признак | Причина и что делать |
|---|---|
| Кадры чёрные | запущено с `-nographics`, или у камеры нет `UniversalAdditionalCameraData`, или URP-ассет не назначен в Graphics/Quality |
| ON = OFF, эффект виден в ON | частицы не на слое из `vfxLayers` (у детей префаба свой слой - проверить всех) |
| Свет эффекта есть и в OFF | свет не на слое VFX (`VfxCapture` гасит в OFF только свет и декали слоёв VFX) |
| Маска героя пустая | герой не на слое Hero, или слишком тёмный (порог 2/255) - добавить подсветку героя |
| Тест висит | сцена не грузится (нет в Build Settings) или действие не запустилось - `seconds` всё равно кончится; смотреть `unity.log` |
| `overdraw/` нет | сборка не Development и не редактор - проход перерисовки выключается сам |
| Ошибка `DebugOverdrawMode ... not referenced` | в `VfxCapture.asmdef` нет ссылки `Unity.RenderPipeline.Universal.ShaderLibrary` |


## Холсты интерфейса в съёмке

Холсты Canvas в режиме Screen Space - Overlay в кадр камеры не попадают. Если в съёмке нужен интерфейс, переводи их на камеру в первом кадре сцены, а не раз в несколько кадров: иначе первые кадры после смены сцены идут без меню (найдено при проверке game-build-check 08.12, там же готовый `GameRecorder`).
