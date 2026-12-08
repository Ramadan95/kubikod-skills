# Сборка Windows из командной строки

Проверено 08.12.2026 на временном URP-проекте (шаблон Universal 3D, Unity 6000.3.23f1, URP 17.3): dev-сборка 15-50 с, релиз 15-20 с, код выхода 0, `build_info.json` и журнал пишутся.

## Где Unity и какая версия

- Версия проекта - строка `m_EditorVersion` в `<проект>/ProjectSettings/ProjectVersion.txt`.
- Редактор: `C:/Program Files/Unity/Hub/Editor/<версия>/Editor/Unity.exe`. На 08.12 у автора стоят `6000.3.23f1` (на ней проверены game-combat, game-vfx, game-animation-integration и этот навык) и `6000.6.0f1`.
- Нет нужной версии - не ставить самому и не поднимать проект на другую версию молча: сказать координатору. Новая ARPG - на 6000.3.23f1, пока координатор не решит иначе.

```powershell
$Proj = "<папка проекта Unity>"
$Ver  = (Select-String "$Proj/ProjectSettings/ProjectVersion.txt" -Pattern '^m_EditorVersion: (.+)$').Matches[0].Groups[1].Value
$U    = "C:/Program Files/Unity/Hub/Editor/$Ver/Editor/Unity.exe"
```

## Установка в проект

1. Скопировать `scripts/unity/GameCheck/` навыка в `Assets/Dev/GameCheck/` (вместе с `Editor/`). Это сборки `GameCheck` (код игры, попадает и в релиз - без ключей ничего не делает) и `GameCheck.Editor` (сборка).
2. В Build Settings: первая сцена - стартовая (меню), дальше все уровни. Сборка берёт только включённые сцены.
3. Код игры, который читает ключи, - только через `GameArgs` ([ключи](flags.md)). Если у игры свой asmdef - добавить ссылку на `GameCheck`.

## Команды

```powershell
# dev: Development Build, для чисел, профайлера и перерисовки (VfxCapture overdraw)
& $U -batchmode -nographics -quit -projectPath $Proj `
     -executeMethod GameCheck.EditorTools.BuildScript.Dev -logFile "$Proj/../Builds/build_dev.log"
# релиз: то, что получит автор и что идёт в запись для видео
& $U -batchmode -nographics -quit -projectPath $Proj `
     -executeMethod GameCheck.EditorTools.BuildScript.Release -buildVersion 0.3.0 -logFile "$Proj/../Builds/build_rel.log"
```

- Ключи: `-buildVersion X.Y.Z` (только релиз; пишется в `PlayerSettings.bundleVersion` = `Application.version`), `-buildOut <папка>`.
- Код выхода 0 - собрано, 1 - нет. Итог - строка `[Build] result Succeeded kind ... size ... MB time ... s errors 0` в логе. Ошибку искать по `error CS` и `[Build]`.
- Таймаут: первая сборка без `Library` - до 5-10 мин (импорт), дальше 1-3 мин. Если лог не растёт 3 мин - смотреть хвост лога, не ждать.
- Редактор с этим проектом должен быть закрыт: batchmode не открывает занятый проект («It looks like another Unity instance is running»). Автор работает в редакторе - копия проекта (`robocopy <проект> <копия> /E /XD Library Temp Logs`) или ждать.
- Сборки - по одной (импорт и компиляция шейдеров грузят все ядра), приоритет `BelowNormal`, если автор за ПК.

## Dev против релиза

| | dev (`BuildScript.Dev`) | релиз (`BuildScript.Release`) |
|---|---|---|
| Флаг | `BuildOptions.Development` | без флагов |
| Зачем | бот с числами, профайлер, `ProfilerRecorder` GC, перерисовка эффектов | smoke обычного запуска, запись для видео, замер кадра, сдача автору |
| Надпись «Development Build» | есть в углу экрана (в запись через RenderTexture не попадает) | нет |
| Папка | `<проект>/../Builds/dev/` - одна, стирается перед сборкой | `<проект>/../Builds/release/<версия>/` - хранится |
| Размер (пустой URP) | ~160 МБ | ~100 МБ |

Числа времени кадра и памяти - только из релиза: dev медленнее и тяжелее. Код проверок (`GameCheck`) лежит в обеих: автор запускает тот же exe, что прошёл smoke.

Перед выкладкой релиза: удалить `<Игра>_BurstDebugInformation_DoNotShip` из папки, архив - через butler.

## Что сборка правит в проекте сама

`BuildScript` выставляет и пишет в лог (`[Build] имя было -> стало`): `enableFrameTimingStats = true`, `runInBackground = true`, `usePlayerLog = true`, `defaultIsNativeResolution = true`, `fullScreenMode = FullScreenWindow`. Обычный запуск обязан открываться на весь экран в родном разрешении (например, 3440×1440): в коде старта игры при запуске без ключей `Screen.SetResolution(Display.main.systemWidth, Display.main.systemHeight, FullScreenMode.FullScreenWindow)`. В проверочных режимах `Screen.SetResolution` не вызывать: Unity запоминает режим окна в реестре, и проверка с окном 1920×1080 ломала обычный запуск.

## Журнал сборок

- Рядом с exe - `build_info.json`: время, вид, версия, итог, Unity, git-коммит и число незакоммиченных файлов, секунды, размер, ошибки, предупреждения, сцены, 15 самых тяжёлых ассетов (МБ).
- `<проект>/../Builds/builds.jsonl` - одна строка на каждую сборку, и удачную, и нет. По ней видно, какая версия какой сборки проверялась и когда размер скакнул.
- В отчёте этапа указывать версию и коммит из `build_info.json` - по ним координатор понимает, что проверено то, что сдано.
- Проект без git - `"git": ""`; для игры этапов заводить git до первой сборки (откат правок, сравнение версий).
