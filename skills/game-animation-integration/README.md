# Анимации в Unity

`game-animation-integration` · Этап 4. Анимации и бой

Подключает клипы к движению и бою в Unity: импорт по clips.json, Animator для ARPG, root motion, события удара и шагов, проверка в batchmode.

## Что умеет

- импорт FBX по описи clips.json: цикл, root motion, события
- Animator: смесь Idle-Walk-Run, удары и умения через CrossFade
- повороты без двойного разворота, переходы без смены опорной ноги
- проверка AnimClipCheck в batchmode

## Когда звать

Клипы готовы, их надо оживить в игре.

Примеры фраз:

- «подключи анимации»
- «переходы дёргаются»
- «удар срабатывает не вовремя»
- «события анимации не приходят»

## Что нужно поставить

- Unity 6 (проверено на 6000.3)

## Что на выходе

- настроенный Animator, импорт клипов, отчёт проверки

## Ограничения

- сами клипы - навык blender-game-animation

## Установка

Скачать один этот навык: [game-animation-integration.zip](https://github.com/Ramadan95/kubikod-skills/raw/main/dist/game-animation-integration.zip). Как поставить - в [общем описании](../../README.md#как-поставить).

## Лицензия и источник

Навык основан на [Mr. Mak Workspace](https://github.com/witnesstodark/mr-mak-workspace) (лицензия MIT) и доработан нами. Текст лицензии оригинала - в файле `LICENSE-upstream.txt` рядом.

[← Каталог навыков](../../README.md)
