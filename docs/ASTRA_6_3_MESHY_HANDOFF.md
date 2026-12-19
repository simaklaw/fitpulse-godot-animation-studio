# Передача Astra 6.3: Meshy rig / hand geometry / finger animation

**Состояние:** работа заморожена по просьбе владельца и передана следующему агенту.  
**Дата фиксации:** 2026-12-19.  
**Основной репозиторий:** `simaklaw/fitpulse-godot-animation-studio`.  
**Базовый `main` на момент фиксации:** `9b87d1a2a2bfc6fda34a38fa391370c8d600b41f`.  
**Статус этого документа:** handoff / техническая передача, не разрешение на изменение production.

> Astra 6.3: начни с этого документа и `AGENTS.md`. Не считай выводы из старых сообщений доказательством, пока не проверишь соответствующие артефакты и исходный GLB. Ни одна из существующих веток ниже не является production-ready.

---

## 1. Цель работы

Получить для персонажа FitPulse корректные, визуально убедительные и анимируемые кисти с пятью различимыми пальцами на каждой руке, сохранив совместимость с исходным персонажем и его существующим mocap/AnimStack-процессом.

Задача состоит из двух независимых частей:

1. **Геометрия:** у кисти должна существовать геометрия пяти пальцев, способная деформироваться независимо. Добавление костей само по себе не создаёт пальцы в сетке.
2. **Скелет / skinning:** joint hierarchy, bind pose, inverse bind matrices, веса вершин и анимационные каналы должны соответствовать одной системе координат и корректно работать совместно.

Не пытайся решить обе части одной операцией Auto Weights. Сначала установи фактическое состояние исходного GLB на уровне glTF, затем выбирай способ исправления на отдельной копии.

## 2. Жёсткие правила репозитория

До любых изменений обязательно прочитать:
- `AGENTS.md`
- `docs/AGENT_PLAN.md`
- этот документ

Основные ограничения:
- Прямые изменения `main` запрещены. Одна задача = одна ветка = один PR.
- Не выполнять merge существующих PR самостоятельно. Они оставлены как диагностические материалы.
- Не редактировать и не перезаписывать `characters/meshy/meshy_rigged.glb` на месте. Только read-only анализ и отдельные sandbox-копии.
- Не ставить `human_approved` / `automated_qa_passed` без реальных доказательств. `human_approved` устанавливает только владелец после визуального просмотра.
- Не ослаблять gates и тесты ради зелёного CI.
- Не генерировать процедурные движения, новые углы, keyframes или IK-починки. Реальное движение — только из AnimStack / mocap.
- Не менять логику приложения в `simaklaw/forma`.
- Не коммитить лицензированные FBX/GLB/текстуры источников SportDemoAnimPack или другие производные, запрещённые `AGENTS.md`. Секреты — только GitHub Secrets.
- Не считать зелёный CI подтверждением анатомического качества.
- После двух неудачных попыток устранения одной и той же ошибки остановиться и зафиксировать блокер, а не бесконечно менять пороги.

## 3. Что проверено на момент передачи

### 3.1 Исходный production GLB

Файл: `characters/meshy/meshy_rigged.glb`.

В read-only Blender CI-аудитах SHA-256 исходного файла до и после импорта совпадал:

```
4523b5f9f568148f5f14b14d293d9b23130dd046f0a0263b2bb3d5fc52b71aab
```

Это подтверждает, что указанные аудиты не изменили исходный GLB. При каждом новом запуске всё равно пересчитывай checksum самостоятельно.

В предыдущем исследовании этой производственной модели фигурировали 24 кости. Не путать её с отдельным исходным AnimStack/mocap rig этапа T3.4, где был найден исходный риг с 161 костью и 228 треками Unreal Take. Это разные источники и разные роли в pipeline.

### 3.2 T7.30 — finger-rig sandbox

PR #67: https://github.com/simaklaw/fitpulse-godot-animation-studio/pull/67  
Ветка: `agent-a/T7.30-meshy-hand-rig-sandbox`.  
Статус на дату передачи: open / Draft / not merged.

Что в PR:
- `animation-pipeline/tools/meshy_hand_rig_math.py`
- `animation-pipeline/tools/meshy_hand_rig_sandbox.py`
- `animation-pipeline/tools/meshy_hand_geometry_math.py`
- `animation-pipeline/tools/inspect_meshy_hand_geometry.py`
- `animation-pipeline/tests/test_meshy_hand_rig_math.py`
- `.github/workflows/t730-meshy-hand-rig-sandbox.yml`
- `docs/audits/T7.30_MESHY_FINGER_RIG_SANDBOX.md`

История:
- Владелец предложил Blender-скрипт с 15 костями пальцев на руку. Исходный скрипт нельзя запускать на рабочей модели: он удаляет все vertex groups выбранных mesh-объектов, удаляет прежние Armature modifiers, создаёт новый скелет всего тела и назначает Auto Weights заново.
- В sandbox-подходе 30 пальцевых костей добавлялись только на копии; production GLB не экспортировался и не менялся.
- Первый Blender прогон сообщил `Bone Heat Weighting: failed to find solution`; назначено 0 из 30 finger groups.
- Позже были исправлены координатные предположения и тестовая математика для анализа геометрии. Один из последующих CI запусков прошёл: [#50271144073](https://github.com/simaklaw/fitpulse-godot-animation-studio/actions/runs/50271144073).
- В предыдущем review-отчёте реальной Meshy-кисти не было показано пяти надёжно раздельных ветвей пальцев; сечения в значительной части длины кисти давали общую область. Это диагностический сигнал, не полноценное доказательство топологии.
- Успешный CI подтверждает прохождение тестов и read-only/sandbox-проверок, но не подтверждает работоспособность пальцев. В PR прямо указано, что новый finger geometry не создаётся и `human_approved=false`.

Вывод: PR #67 — полезная история эксперимента и тестов, но не production solution. Не повторять Auto Weights на всей модели как основной путь.

### 3.3 T7.32 — world-space transform audit и bind-distance diagnostics

PR #69: https://github.com/simaklaw/fitpulse-godot-animation-studio/pull/69  
Ветка: `agent-a/T7.32-meshy-transform-audit-clean`.  
Статус: open / Draft / not merged.  
Head на момент передачи: `4d2741415f84073af3377c706a3f6bb9ba5b875e`.

Файлы PR:
- `animation-pipeline/tools/audit_meshy_hand_transforms.py`
- `animation-pipeline/tools/inspect_meshy_hand_bone_bind.py`
- `.github/workflows/t732-meshy-hand-transform-audit.yml`

Последний подтверждённый CI:
- Run [#50338912705](https://github.com/simaklaw/fitpulse-godot-animation-studio/actions/runs/50338912705) — **success**.
- Artifact ID: `17245986210`, имя `t732-meshy-hand-transform-audit`.
- В artifact включены оба JSON: `meshy_hand_transform_audit.json` и `meshy_hand_bone_bind_diagnostics.json`.
- Повторный запуск [#50338903827](https://github.com/simaklaw/fitpulse-godot-animation-studio/actions/runs/50338903827) был cancelled из-за concurrency; это не итоговый результат.
- Более ранний запуск [#50338874703](https://github.com/simaklaw/fitpulse-godot-animation-studio/actions/runs/50338874703) прошёл без дополнительного bind-distance файла.

Подтверждённые значения из JSON (Blender 5.0.1):
- Armature object world scale: примерно `(0.01, 0.01, 0.01)`.
- Mesh `char1` world scale: примерно `(0.01, 0.01, 0.01)`.
- Размер mesh bounds в world space: примерно `0.782 × 1.088 × 1.748`.
- Bone count, импортированный Blender: 24.
- Вершины, выбранные по группе `LeftHand` с weight >= 0.12: 5,869.
- Вершины, выбранные по группе `RightHand` с weight >= 0.12: 5,949.
- Blender bone world length для `LeftHand`: около 30.1827.
- Blender bone world length для `RightHand`: около 30.1853.
- Продольный world-space span выбранных hand vertices: около 0.17655 (left) и 0.17717 (right).
- Отношение этих величин в отчёте: около 170.96:1 и 170.37:1.
- Начала импортированных Blender bones расположены близко к геометрии кисти: ближайшая вершина к head примерно 0.017 м.
- Концы Blender bones далеко от выбранных вершин: ближайшая вершина к tail примерно 30.03 м.

**Критически важная оговорка:** не трактуй величину 170:1 как доказательство неверного glTF bind pose. glTF skin описывает суставы через node hierarchy и массив `skin.joints`; источник не определяет Blender-поле `Bone.tail` как длину суставной кости. Blender importer может синтезировать отображаемые хвосты костей. Поэтому длинный `Bone.tail` — это повод проверить импорт и исходные node transforms, но не доказательство дефекта inverseBindMatrices. Начало кости (joint origin) рядом с hand vertices — отдельный полезный факт. До прямого чтения GLB binary/JSON/accessors этот вопрос не закрыт.

### 3.4 T7.33 — hierarchy / rest-matrix audit

PR #70: https://github.com/simaklaw/fitpulse-godot-animation-studio/pull/70  
Ветка: `agent-a/T7.33-meshy-rig-hierarchy-audit`.  
Статус: open / Draft / not merged.  
Head: `492c1de7d4dbec6d5b0a6c87a0a0d04e99f2aaa7`.

Файлы:
- `animation-pipeline/tools/audit_meshy_rig_hierarchy.py`
- `.github/workflows/t733-meshy-rig-hierarchy-audit.yml`

CI:
- Run [#50314293793](https://github.com/simaklaw/fitpulse-godot-animation-studio/actions/runs/50314293793) — **success**.
- Artifact ID: `17232779368`, имя `t733-meshy-rig-hierarchy-audit`.
- Artifact содержит `meshy_rig_hierarchy_audit.json`.
- SHA-256 source до/после совпал с указанным выше; `production_asset_modified=false`, `human_approved=false`.

В Blender-представлении не только `LeftHand/RightHand`, но и многие конечности имеют очень длинные synthetic bone tails относительно 1.748 м world-space высоты mesh: например shoulder ~16–17 м, arm ~27 м, forearm/hand ~30 м, leg ~32–41 м. Это ещё один аргумент не интерпретировать длины Blender bones напрямую как расстояния между glTF joints. Этот аудит также пока не является прямой проверкой бинарных `inverseBindMatrices`.

### 3.5 T7.31 geometry math

В ходе этой серии исправлялся диагностический код подсчёта сечений:
- первоначальный алгоритм ошибочно разбивал сплошную ладонь на несколько «пальцев»;
- алгоритм был изменён, чтобы группировать точки по расстоянию и обрабатывать разреженные сечения;
- синтетические unit tests для ладони и пяти пальцев в итоге прошли в T7.30 CI;
- реальные сечения Meshy всё ещё не показали уверенного разделения на пять пальцевых ветвей.

Не воспринимай старые промежуточные RED-запуски как актуальный статус. Финальные ссылки и PR находятся выше.

## 4. Что ещё НЕ сделано

1. **Не разобран напрямую бинарный GLB контейнер**: JSON chunk, BIN chunk, accessors, bufferViews, byte offsets/strides и фактические данные `inverseBindMatrices`.
2. **Не сопоставлены напрямую glTF skin.joints с nodes**: индексы, имена, родители, локальные TRS/matrix, глобальные матрицы и их связь с мешем.
3. **Не рассчитаны skinning/joint matrices по glTF 2.0** для bind pose и не проверена близость результата к ожидаемому identity/допустимому bind-shape поведению.
4. Не проверено, является ли странный хвост Blender bones лишь отображаемой длиной, сгенерированной импортёром, или отражает проблему исходных node transforms.
5. Не проверено корректно, как Blender importer интерпретирует исходные glTF joint nodes и IBM.
6. Нет подтверждённой геометрии пяти самостоятельных пальцев и нет работающей finger-weight distribution.
7. Нет готовой производственной кисти, экспортированного production GLB или визуально принятой анимации кисти.
8. Нет owner review. `human_approved=false`.

## 5. Следующий обязательный этап для Astra 6.3

**T7.34 — Raw glTF skin / node / inverseBindMatrices audit (read-only).**

Начни с исходного файла и формата glTF, не с попытки исправлять Blender armature.

### Stage A — read-only parser и отчёт
1. Зафиксируй SHA-256 и размер исходного `characters/meshy/meshy_rigged.glb`.
2. Прочитай GLB header/chunks по glTF 2.0: magic, version, declared length, JSON chunk и BIN chunk. Не меняй файл.
3. Разбери `scenes`, `nodes`, `meshes`, `skins`, `accessors`, `bufferViews`, `buffers`.
4. Найди mesh node, который ссылается на skin; зафиксируй skin index, skeleton node, массив joint indices и порядок.
5. Для каждого joint запиши node index/name, parent chain, children, local `matrix` либо TRS, рассчитанную global transform и translation.
6. Декодируй `inverseBindMatrices` accessor как MAT4 с учётом componentType, count, byteOffset, bufferView.byteOffset, byteStride и little-endian float32. Учитывай column-major layout glTF. Не предполагай, что данные обязательно плотно упакованы без stride.
7. Сопоставь порядок IBM с `skin.joints`; проверь count >= joints count, finite values, affine last row и матричные determinant/conditioning. Выведи summary, но не модифицируй данные.
8. Проверь vertex attributes `JOINTS_0/WEIGHTS_0` (и при наличии дополнительные sets), индексы joint palette, суммы весов, joint usage и соответствие массива `skin.joints`.
9. Сгенерируй JSON-отчёт, компактную таблицу и диагностическую PNG-схему и приложи их как GitHub Actions artifact.

### Stage B — математическая валидация bind pose
Используй Khronos glTF 2.0 specification и reference guide. Выводи формулу с явно определёнными пространствами матриц. В reference guide для joint matrix указано:

`jointMatrix[j] = inverse(globalTransform) * globalJointTransform[j] * inverseBindMatrix[j]`

Не меняй порядок матриц и не транспонируй их «на глаз». Учти, что glTF хранит 4×4 матрицы в column-major layout. Проверь формулу на маленьком synthetic fixture с известными node transforms и несколькими joints; добавь тесты на parent hierarchy и mesh-node transform.

Проверь, что исходная bind-pose комбинация даёт ожидаемое поведение (обычно identity для корректно согласованных bind transforms, с оговоркой про bind-shape matrix). При необходимости найди точное объяснение в glTF spec и зафиксируй матричные пространства в коде/документации.

### Stage C — сопоставление с Blender
Только после Stage A/B:
- Сопоставь glTF node/joint origins с Blender Bone.head и Blender object transforms.
- Отдельно объясни, как importer сформировал `Bone.tail`; не используй tail как исходное glTF joint position.
- Проверь Blender 5.0.1 import path и, если возможно, сравни с другим поддерживаемым importer/runtime на read-only fixture.
- Не делай apply transforms, rebind, auto weights, retarget или экспорт в этом этапе.

### Stage D — отдельный remediation plan
Только когда raw data докажут точную причину:
- предложи минимальный вариант исправления на копии;
- раздели исправление joint transforms/IBM от задачи создания пальцевой геометрии;
- оцени риск для исходных анимаций;
- спроектируй pose/animation regression tests;
- приложи PNG/JSON и конкретные критерии принятия.
Не вноси исправления в production GLB, пока владелец не рассмотрел отчёт.

## 6. Технические ссылки

- Khronos glTF 2.0 specification — Skins / Joint Hierarchy: https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html#skins
- Khronos glTF 2.0 specification — Nodes and Hierarchy: https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html#nodes-and-hierarchy
- Khronos glTF 2.0 Reference Guide — skinning matrix computation: https://www.khronos.org/files/gltf20-reference-guide.pdf

По спецификации:
- skin.joints — список индексов nodes, используемых как суставы;
- порядок joints должен совпадать с порядком элементов inverseBindMatrices;
- inverseBindMatrices — accessor с float MAT4;
- сами связи «костей» заданы иерархией nodes; glTF не содержит отдельного семантического поля Blender-style Bone.tail.

## 7. Статус PR и веток на момент передачи

| PR | Задача | Состояние | Рекомендация |
|---|---|---|---|
| [#67](https://github.com/simaklaw/fitpulse-godot-animation-studio/pull/67) | T7.30 finger-rig sandbox + geometry diagnostics | Open, Draft, not merged | Оставить как экспериментальную историю; не считать решением |
| [#68](https://github.com/simaklaw/fitpulse-godot-animation-studio/pull/68) | ранняя дублирующая T7.32 ветка | Closed, not merged | Не переоткрывать; дубликат |
| [#69](https://github.com/simaklaw/fitpulse-godot-animation-studio/pull/69) | T7.32 read-only transforms + bind-distance diagnostics | Open, Draft, not merged | Сохранить как доказательства |
| [#70](https://github.com/simaklaw/fitpulse-godot-animation-studio/pull/70) | T7.33 read-only hierarchy audit | Open, Draft, not merged | Сохранить как доказательства |

Существующие PR/ветки не продолжать автоматически. Для T7.34 создать новую ветку от актуального `main`, один PR. Не выполнять merge без отдельного решения владельца.

Все последние относящиеся к задаче GitHub Actions на момент фиксации завершены; активного запуска, который требовал бы ждать, нет. T7.32 основной run #50338912705 — success; T7.33 run #50314293793 — success; T7.30 последняя отражённая проверка #50271144073 — success. В истории есть отменённые/красные промежуточные попытки, они не должны подменять итоговые результаты.

## 8. Ключевые критерии завершения

Нельзя объявлять задачу готовой, пока одновременно не выполнено:

- [ ] Raw GLB parser корректно декодирует nodes, skin, IBM, JOINTS/WEIGHTS; synthetic tests покрывают matrix order, hierarchy, offsets и stride.
- [ ] Bind-pose skinning математически согласован и подтверждён тестами.
- [ ] Показано, как Blender importer отображает joints, и объяснено происхождение длинных tails.
- [ ] Геометрия кисти действительно имеет пять анатомически читаемых пальцев (либо предложена/одобрена безопасная замена кистей).
- [ ] Каждый палец имеет корректные веса на соответствующих вершинах; соседние пальцы и ладонь не получают ошибочные веса.
- [ ] Сгибание/разгибание проверено на отдельных копиях в нескольких тестовых позах без самопересечений и разрывов.
- [ ] Существующие mocap/AnimStack clips сохраняют движение плеча/локтя/запястья; никаких процедурных motion repairs.
- [ ] Источник и production GLB не изменены; SHA-256 зафиксирован до/после.
- [ ] CI публикует JSON, PNG preview и нужные тестовые результаты.
- [ ] Владелец лично просмотрел изображения и только после этого поставил `human_approved`.

## 9. Формат передачи владельцу

Владелец работает с телефона и не использует локальный CLI. В конце каждого этапа дай по-русски:
- что именно проверено или изменено;
- что доказано и что остаётся гипотезой;
- ссылки на PR, CI run и artifact;
- одну понятную рекомендацию следующего шага;
- явно скажи, тронут ли `main` и production GLB.

Не проси владельца запускать Blender/Godot CLI локально.

## 10. Источник истины / freeze

Эта передача создана в отдельной ветке, ответвлённой от `main` SHA `9b87d1a2a2bfc6fda34a38fa391370c8d600b41f`. В ней только документация/навигация handoff. Она не включает изменения кода из PR #67/#69/#70 и не объединяет их.

На дату передачи:
- production GLB не изменён;
- `main` не изменён этой передачей;
- PR #67/#69/#70 оставлены открытыми Draft;
- PR #68 закрыт без merge;
- дальнейшая техническая работа остановлена до передачи Astra 6.3.


### 10.1 PR handoff record

- Документ опубликован в Draft PR [#71](https://github.com/simaklaw/fitpulse-godot-animation-studio/pull/71), ветка `handoff/astra-6.3-meshy-hand-rig`.
- PR #71 основан на `main` SHA `9b87d1a2a2bfc6fda34a38fa391370c8d600b41f` и содержит только `docs/ASTRA_6_3_MESHY_HANDOFF.md`, изменения навигации в `AGENTS.md` и `README.md`.
- PR #67, #69 и #70 обновлены заметкой Freeze/Handoff и ссылкой на этот документ. Они остаются open/Draft и не являются одобренными для merge.
- PR #68 остаётся closed/not merged как дубликат ранней попытки T7.32.
- Ни один из PR не был merged в рамках передачи.
