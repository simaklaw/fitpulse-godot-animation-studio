#!/usr/bin/env bash
set -euo pipefail

mkdir -p out/source out/frames .godot/imported
test -n "$MESHY_API_KEY"
test -s characters/meshy/meshy_textured.glb
MODEL_BYTES="$(stat -c%s characters/meshy/meshy_textured.glb)"
echo "Original unrigged Meshy GLB: $MODEL_BYTES bytes"
test "$MODEL_BYTES" -lt 100000000

python3 - <<'PY'
import base64, json
from pathlib import Path
data = Path("characters/meshy/meshy_textured.glb").read_bytes()
payload = {
    "model_url": "data:application/octet-stream;base64," + base64.b64encode(data).decode("ascii"),
    "target_formats": ["glb"],
    "topology": "triangle",
    "target_polycount": 250000,
    "alpha_thumbnail": True
}
Path("/tmp/meshy_remesh_request.json").write_text(json.dumps(payload), encoding="utf-8")
PY

curl --fail-with-body --silent --show-error \
  -X POST "https://api.meshy.ai/openapi/v1/remesh" \
  -H "Authorization: Bearer $MESHY_API_KEY" \
  -H "Content-Type: application/json" \
  --data-binary @/tmp/meshy_remesh_request.json \
  -o /tmp/remesh_create.json
REMESH_ID="$(jq -er '.result' /tmp/remesh_create.json)"
echo "Meshy remesh task: $REMESH_ID"
printf '{"remesh_task_id":"%s","target_polycount":250000}\n' "$REMESH_ID" > out/meshy_api_tasks.json

for attempt in $(seq 1 180); do
  curl --fail-with-body --silent --show-error \
    "https://api.meshy.ai/openapi/v1/remesh/$REMESH_ID" \
    -H "Authorization: Bearer $MESHY_API_KEY" \
    -o /tmp/remesh_status.json
  STATUS="$(jq -r '.status // "UNKNOWN"' /tmp/remesh_status.json)"
  PROGRESS="$(jq -r '.progress // 0' /tmp/remesh_status.json)"
  echo "Remesh $STATUS $PROGRESS%"
  if [ "$STATUS" = "SUCCEEDED" ]; then break; fi
  if [ "$STATUS" = "FAILED" ] || [ "$STATUS" = "CANCELED" ]; then
    jq '{status,task_error,consumed_credits}' /tmp/remesh_status.json
    exit 1
  fi
  sleep 10
done
test "$(jq -r '.status' /tmp/remesh_status.json)" = "SUCCEEDED"
REMESH_URL="$(jq -er '.model_urls.glb' /tmp/remesh_status.json)"
curl --fail-with-body --location --silent --show-error "$REMESH_URL" -o out/meshy_remeshed.glb
test -s out/meshy_remeshed.glb
jq '{status,progress,consumed_credits}' /tmp/remesh_status.json > out/meshy_remesh_report.json

python3 - <<'PY'
import base64, json
from pathlib import Path
data = Path("out/meshy_remeshed.glb").read_bytes()
if len(data) >= 100_000_000:
    raise SystemExit("Remeshed GLB exceeds Meshy rigging data-URI limit")
payload = {
    "model_url": "data:model/gltf-binary;base64," + base64.b64encode(data).decode("ascii"),
    "height_meters": 1.8,
    "skeleton_template": "meshyrig",
    "include_fingers": True
}
Path("/tmp/meshy_rig_request.json").write_text(json.dumps(payload), encoding="utf-8")
PY
curl --fail-with-body --silent --show-error \
  -X POST "https://api.meshy.ai/openapi/v1/rigging" \
  -H "Authorization: Bearer $MESHY_API_KEY" \
  -H "Content-Type: application/json" \
  --data-binary @/tmp/meshy_rig_request.json \
  -o /tmp/rig_create.json
RIG_ID="$(jq -er '.result' /tmp/rig_create.json)"
echo "Meshy finger-rig task: $RIG_ID"
jq --arg id "$RIG_ID" '. + {rig_task_id:$id}' out/meshy_api_tasks.json > /tmp/tasks.json
mv /tmp/tasks.json out/meshy_api_tasks.json

for attempt in $(seq 1 180); do
  curl --fail-with-body --silent --show-error \
    "https://api.meshy.ai/openapi/v1/rigging/$RIG_ID" \
    -H "Authorization: Bearer $MESHY_API_KEY" \
    -o /tmp/rig_status.json
  STATUS="$(jq -r '.status // "UNKNOWN"' /tmp/rig_status.json)"
  PROGRESS="$(jq -r '.progress // 0' /tmp/rig_status.json)"
  echo "Finger rig $STATUS $PROGRESS%"
  if [ "$STATUS" = "SUCCEEDED" ]; then break; fi
  if [ "$STATUS" = "FAILED" ] || [ "$STATUS" = "CANCELED" ]; then
    jq '{status,task_error,consumed_credits}' /tmp/rig_status.json
    exit 1
  fi
  sleep 10
done
test "$(jq -r '.status' /tmp/rig_status.json)" = "SUCCEEDED"
RIG_URL="$(jq -er '.result.rigged_character_glb_url' /tmp/rig_status.json)"
curl --fail-with-body --location --silent --show-error "$RIG_URL" -o out/meshy_finger_rigged.glb
test -s out/meshy_finger_rigged.glb
jq '{status,progress,consumed_credits,task_error}' /tmp/rig_status.json > out/meshy_rig_report.json
rm -f /tmp/meshy_remesh_request.json /tmp/meshy_rig_request.json

blender --background --python animation-pipeline/tools/audit_meshy_hands_blender.py -- \
  out/meshy_finger_rigged.glb out/meshy_finger_rig_audit.json
python3 - <<'PY'
import json
from pathlib import Path
report = json.loads(Path("out/meshy_finger_rig_audit.json").read_text())
names = report.get("finger_bone_names", [])
print("Finger bones:", names)
if len(names) < 10:
    raise SystemExit(f"Expected articulated fingers (>=10 bones), got {len(names)}")
Path("out/meshy_finger_rig_gate.json").write_text(
    json.dumps({"finger_bone_count": len(names), "finger_bones": names, "verdict": "PASS"}, indent=2)
)
PY

cp "assets sport/"*.ctex .godot/imported/ 2>/dev/null || true
godot --version
xvfb-run -a godot --path . --display-driver x11 --rendering-method gl_compatibility \
  --script animation-pipeline/tools/preview_source_squat.gd -- \
  --pack "res://assets sport/AS_Calisthenics_001_Squats.FBX-15535a030ec924b9640a07499c98abc9.scn" \
  --anim-name "Unreal Take" \
  --map animation-pipeline/reports/meshy_bone_map.json \
  --out-dir out/source \
  --report out/source_pose_report.json

godot --headless --path . --script animation-pipeline/tools/retarget_meshy.gd -- \
  --pack "res://assets sport/AS_Calisthenics_001_Squats.FBX-15535a030ec924b9640a07499c98abc9.scn" \
  --anim-name "Unreal Take" \
  --target out/meshy_finger_rigged.glb \
  --map animation-pipeline/reports/meshy_bone_map.json \
  --out out/bodyweight_squat_meshy_finger.glb \
  --report out/bodyweight_squat_meshy_finger_report.json \
  --loop-seconds 3.2 2>&1 | tee out/godot_retarget.log
test -s out/bodyweight_squat_meshy_finger.glb

python3 animation-pipeline/tools/qc_glb_retarget.py \
  out/bodyweight_squat_meshy_finger.glb \
  animation-pipeline/reports/meshy_bone_map.json \
  --exercise bodyweight_squat \
  --json out/qc_glb_report.json

godot --headless --path . \
  --script animation-pipeline/tools/audit_retargeted_squat_arms.gd -- \
  --glb out/bodyweight_squat_meshy_finger.glb \
  --source-report out/source_pose_report.json \
  --report out/retargeted_arm_pose_report.json
python3 animation-pipeline/tools/qc_arm_pose.py \
  out/retargeted_arm_pose_report.json \
  --json out/qc_arm_pose_report.json

godot --headless --path . \
  --script animation-pipeline/tools/audit_hand_transfer.gd -- \
  --pack "res://assets sport/AS_Calisthenics_001_Squats.FBX-15535a030ec924b9640a07499c98abc9.scn" \
  --anim-name "Unreal Take" \
  --glb out/bodyweight_squat_meshy_finger.glb \
  --report out/hand_transfer_diagnostic.json
python3 animation-pipeline/tools/qc_hand_pose.py \
  out/hand_transfer_diagnostic.json \
  --json out/qc_hand_pose_report.json

xvfb-run -a godot --path . --display-driver x11 --rendering-method gl_compatibility \
  --script animation-pipeline/tools/retarget_meshy.gd -- \
  --render out/bodyweight_squat_meshy_finger.glb \
  --render-dir out/frames \
  --preview-fps 15
test -s out/frames/front_000.png
test -s out/frames/still_0.png
ffmpeg -y -v error -framerate 15 -i out/frames/front_%03d.png \
  -c:v libvpx-vp9 -pix_fmt yuva420p -auto-alt-ref 0 -b:v 0 -crf 32 \
  out/preview_finger_rig.webm
ffmpeg -y -v error -i out/frames/still_%d.png \
  -filter_complex "scale=256:384,tile=4x2" -frames:v 1 out/contact_sheet_finger_rig.png
cp out/frames/still_0.png out/poster_finger_rig.png

if printenv R2_ACCESS_KEY_ID >/dev/null && printenv R2_SECRET_ACCESS_KEY >/dev/null && printenv R2_ACCOUNT_ID >/dev/null; then
  python3 -m pip install --quiet awscli
  export AWS_ACCESS_KEY_ID="$(printenv R2_ACCESS_KEY_ID)"
  export AWS_SECRET_ACCESS_KEY="$(printenv R2_SECRET_ACCESS_KEY)"
  export AWS_DEFAULT_REGION=auto
  aws s3 cp out/meshy_finger_rigged.glb \
    "s3://fitpulse-studio-raw/retarget/meshy-finger-rig/$GITHUB_SHA/meshy_finger_rigged.glb" \
    --endpoint-url "https://$(printenv R2_ACCOUNT_ID).r2.cloudflarestorage.com"
  aws s3 cp out/bodyweight_squat_meshy_finger.glb \
    "s3://fitpulse-studio-raw/retarget/meshy-finger-rig/$GITHUB_SHA/bodyweight_squat_meshy_finger.glb" \
    --endpoint-url "https://$(printenv R2_ACCOUNT_ID).r2.cloudflarestorage.com"
  echo "R2 publication: PASS" > out/r2_publish_status.txt
else
  echo "R2 secrets are not configured; GLBs remain in the ephemeral runner and are not uploaded to public artifacts." > out/r2_publish_status.txt
fi

{
  echo "## Meshy remesh + finger rig rebuild"
  cat out/meshy_api_tasks.json
  cat out/meshy_remesh_report.json
  cat out/meshy_rig_report.json
  cat out/meshy_finger_rig_gate.json
  cat out/qc_glb_report.json
  cat out/qc_arm_pose_report.json
  cat out/qc_hand_pose_report.json
  cat out/r2_publish_status.txt
} >> "$GITHUB_STEP_SUMMARY"

# Run is guarded by the workflow concurrency group to avoid duplicate paid Meshy submissions.
