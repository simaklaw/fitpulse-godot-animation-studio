# Failed T3.2 experimental finger-rig candidate — archived

Archived 2026-12-03 from the frozen evidence branch `grok/T3.2-hand-pose-forearm-review`.

Reason: the experimental 62-bone rig was built from source-derived hand-frame guesses and nearest-segment rigid weight replacement. The resulting mesh visibly deformed/crossed fingers; hand QC failed. It is not approved for production and must not be used as implementation guidance.

Evidence: GitHub Actions run [#46822545735](https://github.com/simaklaw/fitpulse-godot-animation-studio/actions/runs/46822545735), artifact `t32-meshy-forearm-shape-preview` (ID `15576936004`). The report `qc_hand_pose_finger_rig_report.json` recorded aggregate means 158.04° finger-axis and 90.78° palm-normal error (16 samples = 8 times × 2 hands). The L/R breakdown and SHA-256 evidence are documented in `docs/T3.2_FINAL_EVIDENCE.md`.

The original evidence branch `grok/T3.2-hand-pose-forearm-review` remains unchanged. This archive is historical only. Do not copy these files back into active tools, do not export the candidate, and do not weaken QC gates to make it pass. Any new approach requires a materially different architecture and the owner's approval.
