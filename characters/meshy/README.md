# Meshy body (2026-11-21)

Владелец выбрал этот меш вместо Quaternius Superhero.

| | |
|---|---|
| Файл | `meshy_textured.glb` |
| Скелет | **нет** (`skins=0`) |
| Треугольники | ≈464k (для телефона нужно ~15–30k) |
| Текстуры | 3× WebP (`EXT_texture_webp`) |
| `.gdignore` | Godot CI файл не импортирует |

## Что нужно от владельца (блокер ретаргета)

1. **Авториг** в Meshy (кнопка Rig / Auto-Rig) **или** Mixamo / AccuRIG.
2. Экспорт **skinned GLB** (с костями и весами), желательно T-pose или A-pose.
3. Залить в репозиторий, например:
   - `characters/meshy/meshy_rigged.glb` (один профиль), или
   - `meshy_male_rigged.glb` + `meshy_female_rigged.glb` если тела разные.
4. По желанию: упростить меш до ~20k tris **до** или **после** рига (после — аккуратнее с весами).

Проверка локально / в CI:

```bash
python3 animation-pipeline/tools/inspect_character_glb.py characters/meshy/meshy_rigged.glb --require-skin
```

Пока `rig_ready=false` — ретаргет клипов пака **не стартуем** (правило AGENTS.md: не сочинять кости/движение).

Quaternius Superhero остаётся в `characters/quaternius/` как запасной CC0-риг, не целевой.
