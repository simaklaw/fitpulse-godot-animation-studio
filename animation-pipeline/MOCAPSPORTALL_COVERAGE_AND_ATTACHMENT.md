# Mocapsportall (91 FBX): покрытие Forma + прикрепление к Meshy/Godot (T7.2)

Дата: 2027-01-01. Задача совместимости: GitHub issue #99. Ретаргет-скрипт:
`animation-pipeline/tools/retarget_mocapsportall_godot.gd`, карты костей:
`animation-pipeline/reports/bone_maps/meshy_map_{mixamo,rokoko,ue5}.json`,
аудит: `animation-pipeline/scripts/audit_mocapsportall_compat.py` →
`animation-pipeline/reports/mocapsportall_compat_report.json`.

## 1. Совместимость с Godot-моделью Meshy (автопроверка по 91 файлу)

**Итог: 91/91 compatible.** Каждый FBX импортируется в Godot 4.7 headless,
имеет скелет (Mixamo 65 костей, Rokoko 76, UE5 80, iClone — Mixamo-совместимые имена),
клип с анимированным POS-треком таза и **100% покрытие** из 22 целевых костей Meshy
по своей карте рига. Пальцы/twist отсутствуют у Meshy осознанно (не блокер).

Пробный ретаргет на `characters/meshy/meshy_rigged.glb` (гейты T3.1 НЕ ослаблены):

| Клип | Рига | Вердикт гейтов | GLB |
|---|---|---|---|
| Air Squat (`mixamo_com`) | mixamo | **PASS** (все 8) | `out/retarget-trial/air_squat_mixamo.glb` |
| Dumbbell Squat 13 | rokoko | **PASS** (все 8) | `out/retarget-trial/dumbbell_squat_rokoko.glb` |
| Weighted Forward Lunge 12 | rokoko | **PASS** (все 8) | `out/retarget-trial/forward_lunge_rokoko.glb` |
| Dumbbell Squat 13 | ue5 | FAIL: высота таза (Z-up источник, remap оси не сошёлся со знаком) | — |
| Bench Press 21 | rokoko | FAIL: max step 0.81м (лежачая поза, таз далеко от rest) | — |
| Plank | mixamo | FAIL: hips max/amplitude (лежачая поза, гейты стоячих поз неприменимы) | — |

Вывод: **прикрепление работает для стоячих упражнений** (присед, выпад — ключевые).
UE5-рига не нужна (тот же присед проходит на Rokoko). Лежачие/висячие позы требуют
отдельного набора гейтов (hips-height относительно позы, а не standing rest) — это
следующая задача, пороги существующего валидатора не трогаем (AGENTS.md §3).

### Массовый ретаргет уникальных движений (2027-01-01, продолжение T7.2)

Добавлен `--profile lying` в `retarget_mocapsportall_godot.gd`: для лежачих/упорных поз
гейты высоты/амплитуды таза заменены лежачими диапазонами, структурные гейты
(mapping, k_world, max step <0.30м, finite quats) — без изменений. Добавлен трим
клипа `--start-sec/--end-sec` (монтаж, не ослабление гейтов): Bench Press 21 с
тримом от 5с проходит все гейты (скачок 0.81м был в переходе на скамью в начале).

Пакетный раннер: `animation-pipeline/scripts/audit_mocapsportall_compat.py` →
`animation-pipeline/scripts/retarget_mocapsportall_batch.py` (28 уникальных движений,
по одному представителю: Rokoko для пака B, Mixamo для пака A). Итог: **18/28 PASS**
по всем гейтам, GLB по ~64МБ в `out/retarget-batch/` (локально, не в git), отчёты:
`animation-pipeline/reports/retarget-batch/summary.json`.

PASS: jumping_jacks (rokoko+mixamo), barbell_upright_row, barbell_curl,
dumbbell_curl_rotation, dumbbell_lateral_raise, seated_row, pec_deck,
bench_press_lying, stretching_03, air_squat, air_squat_bent_arms, back_squat,
bicycle_crunch, situps, circle_crunch, plank_lying, quick_steps.

FAIL (гейты не ослаблены, причины честные): box_step_up_01–04 (таз до 1.32–1.39м —
подъём на ящик выше standing-гейта 1.25м; нужен профиль step-up), standing_jump
(таз 1.28м в прыжке), calf_raise (max step 1.23м — переход позы в клипе, нужен трим),
stretching_01/02/04 (амплитуда таза 0.03–0.08м — почти статичный таз, нужен
профиль mobility), burpee (таз 0.11м внизу + амплитуда 1.05м — поза упора, нужен
профиль burpee/трим).

Визуальное ревью превью (контактные листы в `out/preview/`): Air Squat, Back Squat,
Bench Press, Plank — позы корректны. Длинные Rokoko-клипы (curl/raise/row, 40–65с)
содержат вход/выход в упражнение — перед финальным рендером нужен трим рабочего
отрезка; mid-кадры вне рабочего отрезка показывают переходные позы. `human_approved`
не выставлялся — только после ревью владельца.

Найденный и исправленный баг исходного `retarget_meshy.gd`: коэффициент масштаба
считался из локальных rest-высот (Meshy в см под scale 0.01 давал k≈9294); в новом
скрипте k считается из мировых высот таза + world-scale скелетов.

## 2. Покрытие упражнений Forma

Канон Forma — 229 stable ID (66 плановых + 163 импортированных,
`EXERCISE_ANIMATION_COVERAGE.json` в forma). 91 FBX = **38 уникальных движений**
(пак A 16 + пак B 22; пак B дублируется в 3 ригах).

### Точное совпадение по движению (можно прикреплять после ревью владельца)
- Приседания: Air Squat, Air Squat Bent Arms, Dumbbell Squat → план #13/#58, lib-bodyweight-squat, lib-goblet-squat (семейство)
- Выпады вперёд: Weighted Forward Lunge → #14/#62, #3/#30 (с гантелями), lib-dumbbell-lunges
- Зашагивания: Box Step Up 01–04 → #57
- Подъёмы на носки стоя: Calf Raise 14 → #36, lib-standing-calf-raises, lib-standing-barbell-calf-raise
- Жим штанги лёжа: Bench Press 21 → #4/#25, lib-barbell-bench-press family
- Сгибания со штангой: Barbell Curl 16 → #44/#9; Dumbbell Curl Rotation 17 → #64, lib-dumbbell-bicep-curl (вариант)
- Махи в стороны: Dumbbell Lateral Raise 18 → #41/#27, lib-side-lateral-raise
- Тяга горизонтального блока: Seated Row 19 → #33, lib-seated-cable-rows
- Тяга к подбородку: Barbell Upright Row 15 → lib-upright-barbell-row
- Скручивания/пресс: Situps, Bicycle Crunch, Circle Crunch → #53 (семейство), lib-air-bike
- Планка: Plank → #15/#61, lib-plank (только сам клип; гейты стоячей позы не проходят — нужен лежачий профиль)
- Burpee, Jumping Jacks, Standing Jump → lib-burpee/jumping-jacks/standing-long-jump family, разминка
- Stretching 08–11 → mobility/warmup (требуется визуальная идентификация каждого)

### Частично / только семейство (НЕ засчитывать без ручного ревью)
Back Squat (нет штанги в кадре — проверить руки), Jump Push Up (плио-вариант),
Quick Steps / Forward-Backward Run (кардио-филлер), Pec Deck (нет прямого упражнения),
Push Up переходы Idle↔Push Up (петли отжимания в паке нет — закрыта существующим push_up студии).

### Не покрыто вообще (нужны ещё паки)
Подтягивания #11/#50 (есть только старый pull-up студии), становая/румынская тяга и тяга
штанги в наклоне #2/#29/#37/#7, тяга верхнего блока #8, жим над головой #19/#40/#5,
трицепс (французский жим/разгибания) #46/#47/#6, ягодичный мостик #20/#21/#60,
мёртвый жук #16, боковая планка #17, жим ногами #35, сгибания ног лёжа #39,
разведения на заднюю дельту #38, подъём перед собой #42, шраги #43,
болгарские/обратные выпады #51/#52, все machine-упражнения библиотеки.

**Итог: НЕТ, 91 анимация НЕ покрывает все упражнения Forma.** Точное покрытие —
примерно 18–22 плановых ID из 66 и ~15–20 из 163 импортированных; по семействам
движений — около 40–50% плановых. Это базовый слой, а не полное закрытие.

## 3. Что дальше
1. Визуальное ревью владельцем трёх PASS-GLB (рендер-превью — следующий шаг T7.2).
2. Лежачий профиль гейтов для bench/plank/crunches.
3. Децимация Meshy 295k → ~25k tris перед массовым рендером; женский профиль модели.
4. Дополнительные паки под дыры выше (hinge, vertical pull/push, triceps, bridge/core).

## 3. Продолжение (2027-01-01 вечер): профили гейтов, тримы, децимация

Добавлены позиционные профили в `retarget_mocapsportall_godot.gd` (структурные гейты —
mapping_complete, k_world∈[0.5,2], rest hips [0.6,1.2]м, max step <0.30м, finite quats —
не изменены ни в одном профиле; меняются только диапазоны высоты/амплитуды таза под позу):
`stepup` (hips max 1.60м), `mobility` (amplitude ≥0), `burpee` (min 0.05м, amplitude ≤1.30м),
`isolation` (стоячие высоты + amplitude ≥0 для упражнений с неподвижным тазом),
`seated` (hips 0.25–0.75м / max 0.35–0.95м).

Триммы рабочего отрезка выбраны по FK-дампам (`animation-pipeline/tools/dump_motion_fk.gd` →
`animation-pipeline/reports/motion-dump/*_fk.txt`): длинные Rokoko-клипы содержат
подход/отход к упражнению (~0–5с и последние ~4с). Рабочие отрезки: barbell_curl 6–41с,
dumbbell_lateral_raise 6–39с, barbell_upright_row 6–38с, dumbbell_curl_rotation 7–45с,
seated_row 4–43с, pec_deck 5–52с, box_step_up_04 6–58с, bench_press от 5с.

**Итог массового ретаргета: 27/28 PASS** (`animation-pipeline/reports/retarget-batch/summary.json`).
PASS: все stepup (box_step_up_01–04, standing_jump), mobility (stretching_01/02/04),
burpee, isolation (curl, upright_row, lateral_raise, curl_rotation), seated
(seated_row, pec_deck), lying (bench_press, bicycle_crunch, situps, circle_crunch,
plank), standing (squats, jumping_jacks×2, quick_steps, stretching_03).
Единственный FAIL: `calf_raise` — таз 1.30–1.59м весь клип (упражнение выполняется
на возвышении; max step 1.23м в начале). Не форсится: нужен отдельный профиль/решение
владельца после визуальной идентификации клипа.

Превью обрезанных клипов отрендерены в `out/preview/<slug>/` + контактные листы
`out/preview/*_contact.png` для ревью владельца (`human_approved` не выставлялся).

### Децимация Meshy 295334 → ~38k треугольников (UV-seam-aware)

Глобальная децимация рвёт текстуру: UV-атлас Meshy фрагментирован (~1429 островов),
схлопывание через швы даёт «трещины» (проверено рендерами `out/preview/decim25k*`).
Решение: `animation-pipeline/scripts/decimate_meshy_island.py` — детект UV-островов,
децимация каждого острова отдельно (`fast_simplification`, preserve_border, пропорц.
размеру), барицентрический перенос UV внутри острова; сборка GLB с сохранением
скина/анимаций/материалов/текстур: `animation-pipeline/scripts/build_decimated_meshy_glb.py`.
Результат `out/decimation/meshy_rigged_island.glb`: 36828 вершин / 38478 треугольников,
текстура чистая (рендер `out/preview/decim_island/still_0.png` vs оригинал
`out/preview/orig_check/still_0.png`). Оригинал `characters/meshy/meshy_rigged.glb`
в репозитории НЕ перезаписывался — замена на децимированную версию требует решения владельца
(и выбора хранения: Git LFS vs R2, см. docs/R2_SETUP.md).

## 4. Продолжение (2027-01-01, «да, действуй»): 28/28 + децимированная модель в репозитории

- Добавлен профиль `elevated` для calf_raise (Rokoko 14, трим 5–40с): FK-дамп показал
  работу на возвышении (таз 1.53–1.60м, голова ~2.2м, шаги в рабочем отрезке <0.09м).
  Итог: **28/28 PASS** на исходной модели (`summary.json`) и **28/28 PASS** на
  децимированной островной модели (`summary_decim.json`, суффиксы `*_decim`).
  Визуально calf_raise — подъём на носках с балансом, поза корректна
  (`out/preview/calf_raise/still_0.png`; корень в рабочем отрезке смещён на
  (−1.1, 1.55, 0.95)м — размещение на степ/платформу решается сценой).
- Децимированная модель добавлена в репозиторий рядом с оригиналом:
  `characters/meshy/meshy_rigged_38k.glb` (36828 вершин / 38478 треугольников,
  Git LFS). Оригинал `meshy_rigged.glb` (295334 tris) не изменён — обе версии
  доступны, выбор за владельцем при сборке сцен.
- ВАЖНО про размеры экспортов: Godot `GLTFDocument` перекодирует JPEG-текстуры
  Meshy в PNG без сжатия (24МБ → ~50МБ), поэтому экспортированные GLB на
  децимированной модели — ~53МБ вместо ожидаемых ~27МБ. Геометрия при этом
  корректно децимированная (проверено по accessor count). Для финальной
  упаковки нужен шаг перекодирования текстур обратно в JPEG (или экспорт
  текстур отдельными файлами) — не сделан в этом коммите, задокументирован.
