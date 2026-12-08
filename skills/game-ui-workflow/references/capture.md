# Снимки интерфейса без окна, проверка и приёмка

Исполнитель делает игру кодом и не видит её. Поэтому каждый экран: PlayMode-тест в batchmode открывает экран кодом игры → `UiCapture` снимает его в 3 разрешениях и проверяет раскладку числами → `ui_sheet.py` собирает лист «все экраны», лист надписей и вердикт → исполнитель **сам смотрит листы** и чинит.

Проверено 08.12.2026: Unity 6000.3.23f1, URP 17.3.0, ugui 2.0.0, Windows, batchmode без `-nographics`. Пример `UiLabTest` (HUD, главное меню, плохое меню × 3 разрешения) - 17-19 с вместе с запуском Unity. Плохое меню ловится: текст не влез, кнопка за краем, кнопка без навигации, шрифт 10 px, наезд надписей; хорошие экраны - `UI GATE PASS`. Серый 128 в интерфейсе остаётся 128 при Bloom + ACES в мире (интерфейс не проходит постобработку, как и в игре с Overlay).

## Что в навыке

| Файл | Что делает |
|---|---|
| `scripts/unity/UiCapture/UiCapture.cs` + `.asmdef` | съёмка и проверка: `<W>x<H>.png`, `_noui.png`, `_ui.png` (только интерфейс с альфой), `.json` (ошибки, тексты, блоки) |
| `scripts/unity/Editor/UiFontBake.cs` | запечь TMP-шрифт с кириллицей из TTF в batchmode |
| `scripts/unity/examples/UiLabTest.cs.txt`, `UiLabTests.asmdef.txt` | проверенный пример: сцена, HUD, меню, плохое меню |
| `scripts/ui_sheet.py` | лист `sheet_all.jpg`, `texts.jpg`, `_marked.jpg`, `report.json`, `UI GATE PASS/FAIL` |
| `scripts/icon_sheet.py` | лист и проверка набора иконок |

## Установка в проект

1. `scripts/unity/UiCapture/` → `Assets/Dev/UiCapture/`; `scripts/unity/Editor/UiFontBake.cs` → `Assets/Editor/`.
2. TMP Essential Resources (один раз) и шрифт - [вид](look.md#шрифт).
3. Тестовая сборка `Assets/Tests/PlayMode/UiShots.asmdef`: ссылки `UnityEngine.TestRunner`, `UnityEditor.TestRunner`, `UiCapture`, `UnityEngine.UI`, `Unity.TextMeshPro`, `Unity.RenderPipelines.Universal.Runtime`, `Unity.RenderPipelines.Core.Runtime`, сборка игры; `overrideReferences: true`, `precompiledReferences: ["nunit.framework.dll"]`, `defineConstraints: ["UNITY_INCLUDE_TESTS"]` (образец `UiLabTests.asmdef.txt`). Код игры без asmdef тест не видит - завести asmdef игре.
4. Холсты интерфейса - на слое `UI` (5), как по умолчанию.

## Сценарий съёмки настоящей игры (шаблон)

```csharp
public class UiShots
{
    static string Out => System.Environment.GetEnvironmentVariable("UI_OUT") ?? "UiShots";
    static readonly string[] Hud = { "HealthVessel", "FuryVessel", "SkillBar", "XpBar", "BossBar", "Minimap", "Quest" };

    [UnityTest] public IEnumerator MainMenu()
    {
        yield return SceneManager.LoadSceneAsync("MainMenu");
        yield return new WaitForSeconds(0.5f);                    // анимация открытия закончилась
        yield return UiCapture.Shot(new UiShotSettings { outDir = Out, screen = "main_menu", kind = "menu" });
    }

    [UnityTest] public IEnumerator HudBoss()
    {
        yield return SceneManager.LoadSceneAsync("Crypt_Boss");
        var dev = Object.FindFirstObjectByType<DevState>();      // свой помощник игры: поставить состояние кодом
        dev.HeroHealth(0.25f); dev.Fury(100); dev.StartCooldown(1, 5.4f); dev.BossPhase(2); dev.DropLoot("rare");
        yield return new WaitForSeconds(0.3f);
        yield return UiCapture.Shot(new UiShotSettings { outDir = Out, screen = "hud_boss", kind = "hud", blocks = Hud });
    }
}
```

- Экран открывается **кодом игры** (тот же метод, что вызывает кнопка), а не собирается тестом заново.
- Состояние для снимка - худший честный случай: длинное имя предмета, 4 строки лога лута, 3 полоски элит рядом, перезарядки на всех слотах, низкое здоровье - так ловится наезд и обрезка.
- `blocks` - имена групп HUD; проверяется их взаимное перекрытие (больше 2% меньшего - FAIL). Без `blocks` берутся прямые дети корневых холстов.
- `kind`: `hud` (пороги площади и зоны героя), `menu` и `popup` (проход геймпадом).

## Запуск без окна и звука

```powershell
$U = "C:/Program Files/Unity/Hub/Editor/6000.3.23f1/Editor/Unity.exe"
$env:UI_OUT = "D:/work/ui_shots/2026-12-08"
& $U -batchmode -projectPath "<проект>" -runTests -testPlatform PlayMode -testFilter UiShots `
     -testResults "$env:UI_OUT/results.xml" -logFile "$env:UI_OUT/unity.log"
python "<навык>/scripts/ui_sheet.py" $env:UI_OUT --expect main_menu,pause,settings_graphics,settings_audio,settings_controls,hud_combat,hud_boss,death,victory,inventory,skill_window,tooltip_item
```

- **Без `-nographics`** - иначе нечем рисовать. Без `-quit` вместе с `-runTests`. Окно не открывается, звук выключен (`AudioListener.volume = 0` на время снимка).
- Редактор с этим проектом не должен быть открыт. Если автор в редакторе - копия проекта для съёмки.
- Успех в логе: `UICAPTURE <экран> <W>x<H> fails=N warns=M` на каждый снимок, `result="Passed"` в results.xml (тест не падает от ошибок раскладки - вердикт даёт `ui_sheet.py`).

## Проверки и пороги

| Тип | Что значит | Порог |
|---|---|---|
| `offscreen` | элемент за краем кадра (с учётом масок прокрутки) | FAIL у текста и кнопок, WARN у украшений |
| `outside_safe` | текст или кнопка вне безопасной зоны (2% высоты; шире 3440×1440 - центр) | WARN |
| `text_overflow` | текст вылез за свою рамку (по ширине больше 2 ед., по высоте больше 20% кегля) | FAIL |
| `text_truncated` | TMP обрезал текст (режим Truncate/Ellipsis) | FAIL |
| `text_small` | кегль в кадре меньше 14 px на 1080 (19 на 1440) | WARN; меньше 0.75 порога - FAIL |
| `text_outside_panel` | текст выходит за свою подложку | WARN |
| `text_overlap` | две надписи наезжают (больше 15% меньшей) | FAIL |
| `text_fallback_font` | буквы взяты из запасного шрифта (нет в основном) | FAIL |
| `legacy_text` | старый `UI.Text` | WARN |
| `block_overlap` | группы HUD перекрываются (больше 2% меньшей) | FAIL |
| `block_missing` | группа из `blocks` не найдена или не видна | WARN |
| `nav_no_start` | в меню нет выбранной кнопки - геймпад ничего не выделит | FAIL |
| `nav_unreachable` | кнопку не достать стрелками от первой | FAIL |
| `hud_heavy` | HUD (kind=hud) занимает больше 12% кадра / 18% | WARN / FAIL |
| `hud_center` | интерфейс закрывает больше 3% зоны героя (центр 30% × 45%) | FAIL |
| `contrast` | грубый контраст текста к фону ниже 3:1 | WARN |
| `blank`, `no_ui`, `missing` | пустой кадр, интерфейса нет, нет снимка разрешения или экрана из `--expect` | FAIL |

WARN - объяснить в отчёте или чинить. Порог правится по приёмке координатора - здесь и в `ui_sheet.py` в одном заходе.

## Как смотреть листы (обязательно глазами)

Открыть `sheet_all.jpg`, потом `texts.jpg` каждого экрана, при сомнении - `<W>x<H>_marked.jpg`. Ответить письменно в отчёте:
1. На 3440×1440 главное меню и надписи по центру, HUD собран внизу по центру, не растянут по углам?
2. На 1920×1080 ничего не налезло (самый тесный случай)?
3. Иерархия: на уменьшенном кадре видны здоровье, панель умений, босс; подписи и опыт - тише?
4. В `texts.jpg` все буквы одного роста и одного шрифта, нет квадратиков, Ё на месте, текст читается на своей подложке?
5. Выбранная кнопка меню видна сразу (рамка, не только оттенок)?
6. Перезарядка: тёмный сектор и число читаются на любой иконке; «недоступно» серое отличается от «перезарядки»?
7. Стиль свой, не похож на интерфейс Diablo Immortal (рамки, шары, шрифты)?

## Список экранов

Обязательные для сдачи этапа (имена - для `--expect`): `main_menu`, `pause`, `settings_graphics`, `settings_audio`, `settings_controls`, `hud_combat` (пачка рядовых, перезарядки), `hud_boss` (полоса с фазами, низкое здоровье, 100% ярости), `hud_loot` (подписи лута разной редкости, лог подбора), `death`, `victory`, `inventory` (с тултипом сравнения), `skill_window`. Каждый - в 1920×1080, 2560×1440, 3440×1440.

## Понятно за 3 секунды

1. Кадр `hud_boss` 2560×1440 (из записи боя, не из лаборатории).
2. Свежий исполнитель (новый помощник без контекста игры, можно дешёвая модель) получает только картинку и вопрос: «Это кадр игры. Посмотри как игрок, 3 секунды. Ответь коротко: 1) сколько здоровья у героя примерно (в долях)? 2) какое умение можно нажать прямо сейчас? 3) где опасность? 4) куда идти / что делать?».
3. Сверить с правдой кадра. 4 из 4 - принято. Ошибка в ответе - не «исполнитель невнимателен», а элемент не читается: чинить его (размер, контраст, движение) и повторить на новом кадре.

## Запись для приёмки

Снимки - самопроверка. Приёмка - по записи боя с игровой камеры 2560×1440 60 к/с отдельной сборкой ([game-build-check](../../game-build-check/SKILL.md): `-bot full -seed 7 -record <папка>`), плюс `-smoke` с кадрами 3440×1440. Что должно быть видно в записи - в SKILL.md, раздел «Приёмка».

## Если что-то не так

| Признак | Причина и что делать |
|---|---|
| Кадр без интерфейса, хотя холсты есть | холст не на слое, который видит камера съёмки (`UiCapture` берёт слои корневых холстов; по умолчанию UI = 5) или холст World Space - он рисуется миром |
| Интерфейс мелкий/сдвинут, прямоугольники в json крошечные | код раскладки берёт `Screen.width` вместо размера холста; или камера холста без `targetTexture` (в `UiCapture` она ставится) |
| Буквы разного роста и сдвинуты по высоте в части надписей | камера холста далеко от начала координат: не хватает точности float (08.12 камера на y=-50000 так ломала текст, исправлено - камера съёмки в нуле, ортографическая). В игре с Screen Space - Camera - то же правило |
| NullReferenceException в `TMP_Settings` | не импортированы TMP Essential Resources |
| Буквы из другого шрифта (`text_fallback_font`) | в атласе основного шрифта нет знаков - перезапечь `UiFontBake` с нужным набором |
| Свой способ съёмки через URP camera stack (камера-наложение для интерфейса) даёт кадр без интерфейса | 08.12 так и вышло при `Camera.Render()` базовой камеры - поэтому `UiCapture` рисует интерфейс отдельным проходом в прозрачную текстуру и складывает с миром на процессоре |
| `nav_no_start` в меню, хотя кнопка выделена мышью | при открытии не вызван `EventSystem.SetSelectedGameObject` |
| Тест висит | сцена не в Build Settings или экран не открылся - смотреть `unity.log` |
