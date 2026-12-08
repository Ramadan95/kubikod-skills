# Импорт и Animator для ARPG (Unity)

## Импорт: что ставит `ClipsJsonImport.cs`

| Настройка клипа (Animation tab) | Значение | Почему |
|---|---|---|
| Rig → Animation Type | `Humanoid` или `Generic` из поля `rig` описи; Avatar из этой модели | люди - Humanoid, существа - Generic |
| Name | имя Action без `Armature|` | состояния Animator и код обращаются по имени |
| Loop Time | `loop` из описи | |
| Loop Pose | выключено | стык цикла сделан в Blender; Loop Pose подмешивает позу и двигает ступни |
| Root Transform Rotation | Bake Into Pose, Based Upon Original | клип не поворачивает объект: поворачивает код (нет двойного разворота) |
| Root Transform Position (Y) | Bake Into Pose, Original | высота прыжка остаётся в позе |
| Root Transform Position (XZ) | клип на месте: Bake Into Pose; `root_motion: true`: не в позу, Original | путь корня отдаётся объекту только у умений с перемещением |
| Events | из `events`: функция = имя события, `int` или `string` параметр, время = кадр / длина | события кладёт аниматор, а не программист руками |

Меняешь опись - сделай Reimport у FBX (`AnimClipCheck` делает это сам).

## Humanoid или Generic

- **Humanoid** - герой и враги-люди: общие клипы на всех людях, Foot IK, зеркалирование. Кости скручивания, вспомогательные кости брони и гнёзда оружия в Avatar не входят: их ключи доходят до игры, только если в клипе Mask → Transform они включены (по умолчанию маски нет - идут все). Проверка: кадры `AnimClipCheck` - наплечник и топор двигаются как в Blender. Скручивание без ключей - ограничением Twist Correction (Animation Rigging) или ключами в клипе (character-rig).
- **Generic** - звери, пауки, крылатые, хвостатые: Root Node = `Root`, клипы только для своего скелета.
- У Humanoid ступни после ретаргета могут чуть плавать: у состояний Locomotion включай **Foot IK**; сравни запись с и без.

## Структура Animator героя

```
Base Layer (весь герой)
  Locomotion  - Blend Tree 1D по Speed: Idle 0, Walk = speed_mps Walk (≈1,4), Run = speed_mps Run (≈6,4); Automate Thresholds выкл.
  Combo1, Combo2, Combo3, Cleave, Leap, WhirlIn → WhirlLoop → WhirlOut, Rush, Roar, Dodge, HitHeavy, Death, Victory
UpperBody (маска: от Spine вверх и руки, Override, вес 0)   - только действия на бегу (если дизайн их требует)
HitAdd (Additive, вес 1)                                    - лёгкое получение удара, не прерывающее удар героя
```

**Кто переключает.** Состояния ударов, умений, рывка, реакций и смерти включает **код боя** (`CrossFadeInFixedTime`), а не условия переходов Animator: окна отмены и буфер команд живут в коде по событиям клипа (game-combat). В Animator остаются только автоматические переходы: Locomotion по Speed и «конец клипа → Locomotion».

| Переход | Длительность (фиксированная, с) | Exit Time |
|---|---|---|
| Idle ↔ Walk ↔ Run | смесь в Blend Tree, `SetFloat("Speed", v, 0.1f, dt)` - сглаживание 0,08-0,12 с | - |
| Locomotion → удар / умение | 0,05 | нет |
| Удар → следующий удар серии (в окне `ComboOpen…ComboClose`) | 0,03-0,05 | нет |
| Удар → Locomotion по `MoveCancel` | 0,10-0,12 | нет |
| Конец удара или умения → Locomotion | 0,10 | да: (кадров - 3) / кадров - чтобы свой возврат в стойку успел сыграть |
| Любое → Dodge | 0,03 | нет |
| Любое → HitHeavy | 0,05 | нет |
| Любое → Death | 0,08, после - никаких переходов | нет |
| WhirlIn → WhirlLoop → WhirlOut | 0 (клипы стыкуются позой) | WhirlIn: да, 1,0; выход - код |

Длиннее 0,15 с на ударах нельзя: удар «запаздывает» и замах смазывается. Короче 0,03 - видно щелчок позы. Если на переходе всё равно щелчок, это не повод удлинять смешивание: правь клип (конец удара = начало стойки, `--end-match Idle` в blender-game-animation).

**Слой корпуса (UpperBody).** Только для действий, которые не останавливают ноги (например, рёв-клич в game-combat не меняет скорость). Маска Humanoid: Body, Head, обе руки и кисти; без ног и корня. Вес слоя кодом: 0 → 1 за 0,1 с, обратно за 0,15 с. Удары серии и умения берсерка - на базовом слое целиком: герой бьёт с места, ноги в клипе.

**Аддитивная реакция (HitAdd).** HitLight как аддитивный клип (опорная поза - кадр 0): вздрагивание поверх удара, удар не прерывается. Тяжёлый удар и оглушение - полной сменой состояния.

**Скорость клипа.** `animator.SetFloat("Speed", v)` даёт смесь; при баффе скорости атаки (клич) - множитель скорости у состояний ударов (параметр `AttackSpeed`, Multiplier), таблица кадров остаётся той же, события сдвигаются вместе с клипом.

**Culling Mode:** герой - Always Animate; враги - Cull Update Transforms (за кадром не считаются кости, но события и root motion идут).

## Движение кодом и root motion

```csharp
[RequireComponent(typeof(Animator), typeof(CharacterController))]
public class HeroMotor : MonoBehaviour
{
    Animator an; CharacterController cc;
    public Vector3 codeVelocity;        // скорость от управления (м/с), считает контроллер героя
    public float rootMotionScale = 1f;  // для умений: нужная длина / длина корня клипа из clips.json
    public bool useRootMotion;          // true на время Dodge, Combo3, Rush, Leap

    void Awake() { an = GetComponent<Animator>(); cc = GetComponent<CharacterController>(); an.applyRootMotion = true; }

    // Вызывается вместо применения root motion: решаем сами, что двигает героя в этот кадр
    void OnAnimatorMove()
    {
        Vector3 d = useRootMotion ? an.deltaPosition * rootMotionScale : codeVelocity * Time.deltaTime;
        d.y = 0f;                                   // высоту держит контроллер и гравитация; прыжок - в позе
        cc.Move(d + Vector3.down * 0.5f * Time.deltaTime);
        // поворот: только код (transform.rotation), an.deltaRotation не применяем
    }
}
```

- Почему так: стены и толпа ловит `CharacterController.Move`, длина рывка и прыжка точная в метрах (game-combat требует метры), а клип даёт форму движения (разгон, гашение).
- `rootMotionScale` = длина умения в игре / `|root_displacement_m|` клипа. Прыжок к цели на 3 м при клипе 6 м → 0,5; на 8 м → 1,33. Масштаб > 1,5 - заметно «летит»: нужен второй клип.
- `AnimClipCheck` сверяет путь корня в Unity с Blender (допуск 5 см) и что клип на месте не уводит объект дальше 2 см.

## Приёмник событий

```csharp
public class AnimEvents : MonoBehaviour   // на том же объекте, что Animator
{
    public HitboxController hitbox; public FootstepAudio steps; public CombatFx fx;
    public void SwingStart(AnimationEvent e) => hitbox.OnSwingStart(e.intParameter);
    public void HitOn(AnimationEvent e)  => hitbox.OnHitOn(e.intParameter);
    public void HitOff(AnimationEvent e) => hitbox.OnHitOff(e.intParameter);
    public void ComboOpen(AnimationEvent e)  { /* очередь команд: окно открыто */ }
    public void ComboClose(AnimationEvent e) { }
    public void MoveCancel(AnimationEvent e) { }
    public void Fx(AnimationEvent e) => fx.Play(e.stringParameter);
    public void Step(AnimationEvent e)
    {
        if (e.animatorClipInfo.weight < 0.5f) return;   // в смеси Walk/Run шаги приходят от обоих клипов
        steps.Play(e.stringParameter == "L");
    }
}
```

- Метод на каждое имя события обязателен: событие без приёмника пишет ошибку в лог каждый раз.
- `HitOn/HitOff` чужого (уходящего) удара отбрасывает хитбокс по `swingId` (game-combat).
- **Шаги и звук.** Кадры `Step` ставит аниматор на кадр касания (ходьба - пятка, бег - середина стопы); звук шага - в тот же кадр, громкость от скорости, без повторов одного файла подряд ([game-audio-workflow](../../game-audio-workflow/SKILL.md)). Проверка по записи: звук совпадает с касанием ±1 кадр 60 к/с.

## Другие движки

Three.js: `AnimationMixer`, клип на месте, движение кодом; события - свои маркеры по времени из `clips.json` (у glTF нет событий), проверять, что маркер срабатывает и при `crossFadeTo`. UE: Animation Notifies из той же описи, Root Motion из Montage только для умений. Правила раздельного поворота, фазы шага и гашения событий те же.
