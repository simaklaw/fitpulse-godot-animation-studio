# T7.43, стадия 3 — импорт Blender/Godot и публикация R2

## Workflow уже подготовлен в репозитории

Активный workflow находится в .github/workflows/import-graft-glb.yml в отдельном Draft PR #85:
https://github.com/simaklaw/fitpulse-godot-animation-studio/pull/85

PR #85 основан на ветке PR #83 и создан отдельно, чтобы не менять рабочие ветки другого агента.

После включения PR #85 в цепочку T7.43 владельцу не нужно вручную копировать YAML. Запуск доступен через GitHub Actions → Import Grafted Hand GLB (Blender 5.0.1 + Godot 4.7.2) → Run workflow.

## Что уже подтверждено

GitHub Actions run #50600864150 прошёл успешно:
https://github.com/simaklaw/fitpulse-godot-animation-studio/actions/runs/50600864150

- Female GLB детерминированно пересобран вне git: 11 295 700 байт.
- SHA-256 GLB: c0a85e7daf1778eabe80d00fb2810350864f8f40904d6e8a9f8827c7382829d3.
- Blender 5.0.1: один armature, 64 кости; основной mesh — 152 728 из 152 728 вершин со skin weights.
- Godot 4.7.2: один skeleton, 64 кости, один skinned mesh, SKIN=true.
- SHA-256 production GLB до и после совпадает: 4523b5f9f568148f5f14b14d293d9b23130dd046f0a0263b2bb3d5fc52b71aab.
- Артефакт: t743-grafted-hand-import-reports:
https://github.com/simaklaw/fitpulse-godot-animation-studio/actions/runs/50600864150/artifacts/17355981421
Внутри только JSON/text reports; сам GLB в артефакт не попадает.

Blender также сообщил один вспомогательный unskinned mesh Icosphere (42 вершины, без vertex groups). Это не персонажный skin и он отдельно отражён в отчёте; основной персонаж прошёл полную проверку.

## Cloudflare R2 — единственный оставшийся внешний шаг

Публикация R2 выключена по умолчанию. В run #50600864150 она была пропущена, потому что publish_r2=false; никаких секретов не добавляли и не использовали.

Для публикации после того, как владелец решит её включить, нужны все четыре GitHub Actions secrets:
- R2_ACCOUNT_ID
- R2_ACCESS_KEY_ID
- R2_SECRET_ACCESS_KEY
- R2_BUCKET

Workflow проверяет наличие всех четырёх. Если хотя бы одного нет, загрузка не выполняется и артефакт содержит явное сообщение. GLB не коммитится в git и не прикладывается к GitHub Actions artifact.

## Ограничения

Этот smoke test подтверждает сборку, сериализацию и импорт Female graft GLB в Blender 5.0.1 и Godot 4.7.2. Он не означает, что кисть уже одобрена владельцем для production. human_approved остаётся false; визуальное ревью, упражнения/анимации и контракт forma проверяются отдельно.

Production GLB остаётся неизменённым: 4523b5f9…52b71aab.
