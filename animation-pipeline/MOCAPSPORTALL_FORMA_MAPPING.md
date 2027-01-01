# Mocapsportall → Forma: карта соответствия (T7.1)

Источник Forma: `docs/EXERCISE_ANIMATION_COVERAGE.json` — 229 stable ID (66 плановых записей в программах + 163 импортированных из библиотеки). Именно эти 229 и есть канонический охват из `EXERCISE_ANIMATION_INVENTORY.md`. Полный импортированный каталог в коде шире (673 `lib-*` id в generated-файле), но реестр покрытия сознательно ведёт 163 — сверяться нужно с реестром, иначе цифры не сойдутся с CI.

## Что пришло в архиве

- **Пак A «mocap sport.zip»** — 25 FBX, риг Mixamo (`mixamorig:*`), 16 уникальных движений (+ переходы Start/End и дубли `(1)` с другими хешами — не байт-в-байт копии, обе версии сохранены до визуальной проверки).
- **Пак B «Mocap_Pack_06_Fitness_and_Workout.zip»** — 22 движения × 3 рига = 66 FBX: Rokoko Default, UE5 (`pelvis/spine_01…`), iClone (`mixamorig:*`). Для ретаргета на Meshy брать Rokoko или UE5; iClone — запасной.
- Итого 91 FBX, 38 уникальных движений (16+22), из них ~9 переходных/позировочных, ~29 рабочих.

## Карта соответствия

| Mocap-клип | Пак | Вердикт | Упражнения Forma | Комментарий |
|---|---|---|---|---|
| Air Squat | pack-a | exact | Приседания (#13,#58); lib-bodyweight-squat | Bodyweight squat. Arms variant also present. |
| Air Squat Bent Arms | pack-a | exact | Приседания (#13,#58) | Variant, use if Air Squat arms look wrong. |
| Back Squat | pack-a | partial | Приседания со штангой (#1,#22,#28); Фронтальные (#65) | Barbell on back implied by name only - check hands/bar in render; no bar mesh likely. Do NOT label exact until visual check. |
| Bicycle Crunch | pack-a | exact | Скручивания (#53) - partially; lib-air-bike | Bicycle crunch = air bike. #53 is generic crunches - family only. |
| Circle Crunch | pack-a | partial | Скручивания (#53) | Rotational crunch variant. |
| Situps | pack-a | exact | lib-sit-up / скручивания #53 (family) | Classic sit-up. |
| Plank | pack-a | exact | Планка (#15,#61); lib-plank | Hold/static - loop trivially. |
| Start Plank / End Plank | pack-a | transition | - | Transition into plank, not a hold loop. |
| Push Up To Idle / Idle To Push Up | pack-a | transition | Отжимания (#10,#59) - transitions only | Enter/exit clips. The looping push-up itself is NOT in pack A - it must be extracted from middle of transition or taken from pack B? Pack B has no push-up. Existing fitpulse push_up.mp4 already covers #10. |
| Jump Push Up | pack-a | partial | Отжимания (#10) plyo variant; lib-plyo-push-up | Explosive push-up, not standard. |
| Burpee (+Start/End) | pack-a | exact | lib-burpee (if present in imported 163) | Full burpee cycle. |
| Jumping Jacks (+Start/Stop) | pack-a | exact | lib-jumping-jacks / warmup | Loop + transitions. |
| Quick Steps | pack-a | partial | warmup / cardio | Fast feet - generic cardio filler. |
| 01-04 Box Step Up And Down | pack-b | partial | Зашагивания (#57) | Step-up, 4 variants (height/side). #57 is step-ups - good family match. |
| 05 Forward Backward Run | pack-b | partial | warmup/cardio | Treadmill-style run - filler, no direct plan exercise. |
| 06 Jumping Jacks | pack-b | exact | lib-jumping-jacks | Duplicate of pack A concept, Rokoko rig. |
| 07 Standing Jump | pack-b | partial | lib-standing-long-jump / star-jump (family) | Vertical jump. |
| 08-11 Stretching 01-04 | pack-b | partial | mobility/warmup, lib-*-stretch | Generic stretches, need per-clip visual ID before assigning. |
| 12 Weighted Forward Lunge | pack-b | exact | Выпады (#14,#62); Выпады с гантелями (#3,#30); lib-dumbbell-lunges | Forward lunge. Reverse/Bulgarian lunges (#51,#52) NOT covered. |
| 13 Dumbbell Squat | pack-b | exact | Приседания (#13,#58); Гоблет (#65 family) | Dumbbell squat. |
| 14 Calf Raise | pack-b | exact | Подъёмы на носки (#36); lib-standing-calf-raises | Standing calf raise. Seated calf raise NOT covered. |
| 15 Barbell Upright Row | pack-b | exact | lib-upright-barbell-row | Upright row. |
| 16 Barbell Curl | pack-b | exact | Сгибания со штангой (#44); Сгибания на бицепс (#9); lib-…barbell curl | Standing barbell curl. Hammer/preacher/concentration NOT covered. |
| 17 Dumbbell Curl Rotation | pack-b | partial | Сгибания рук с гантелями (#64); lib-dumbbell-bicep-curl | Rotational curl variant. |
| 18 Dumbbell Lateral Raise | pack-b | exact | Махи в стороны (#41); Разведение гантелей в стороны (#27); lib-side-lateral-raise | Lateral raise. Front raise (#42) NOT covered. |
| 19 Seated Row | pack-b | exact | Тяга горизонтального блока (#33); lib-seated-cable-rows | Seated cable row. One-arm dumbbell row (#24,#26,#66) NOT covered. |
| 20 Pec Deck | pack-b | partial | lib-machine-bench-press? / flyes family | Machine pec deck - no direct plan exercise; flyes (#32) are dumbbell, different. |
| 21 Bench Press | pack-b | exact | Жим штанги лёжа (#4,#25); lib-…bench-press | Barbell bench press. Dumbbell/incline/close-grip variants NOT covered by this clip. |
| 22 Biceps Pose | pack-b | none | - | Posing clip, not an exercise. Filler only. |

## Чего НЕ хватает (главные дыры)

1. **Подтягивания (#11, #50)** — в обоих паках нет. Закрыто только существующим `fitpulse/assets/fitpulse/pull-up/` (male+female mp4), но не новым mocap.
2. **Становая / румынская тяга (#2,#29,#37), тяга штанги в наклоне (#7), тяга верхнего блока (#8)** — нет hip-hinge и vertical-pull клипов. Пак B даёт seated row, но не bent-over row.
3. **Жим над головой / армейский (#19,#40,#5)** — нет overhead press.
4. **Французский жим / разгибания на блоке (#46,#47,#6)** — нет triceps extension.
5. **Ягодичный мостик (#20,#21,#60), мёртвый жук (#16), боковая планка (#17)** — нет. Планка (#15,#61) — есть.
6. **Жим ногами (#35), сгибания ног лёжа (#39), разведения на заднюю дельту (#38), подъём перед собой (#42), шраги (#43)** — нет.
7. **Болгарские/обратные выпады (#51,#52)** — только forward lunge.
8. Женский профиль Meshy-модели пока один (male) — female рендер существующим пайплайном студии не закрыт для новых клипов.

## Итог по цифрам

- Канон Forma: **229** упражнений (66 плановых + 163 импортированных).
- Точное совпадение по движению: **~14 плановых ID** (присед×2, планка×2, скручивания, выпады×4, calf, bench press×2, barbell curl, lateral raise×2, seated row) + **~10 импортированных** (`lib-bodyweight-squat`, `lib-standing-calf-raises`, `lib-upright-barbell-row`, `lib-dumbbell-bicep-curl`, `lib-side-lateral-raise`, `lib-seated-cable-rows`, bench-press family…).
- По семействам движений (family, как в реестре: squat-knee-dominant, horizontal-push…) закрывается заметно больше — грубо 40–50% плановых упражнений можно показать родственным клипом, но по правилу Forma «generic animation is not silently substituted» это НЕ считается покрытием без ручного ревью.
- **Вывод: НЕТ, этого недостаточно для закрытия всех упражнений Forma.** Это хороший базовый слой (~1/3 плановых точно + переходы для отжиманий/планки), но тяги, жимы над головой, трицепс, hinge, мосты, мёртвый жук и подтягивания требуют ещё минимум 2–3 паков или до-съёмки mocap.
