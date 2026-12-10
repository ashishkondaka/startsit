# Model versions (configs only; weights stay on the Mac)

Each fine-tuned model is about 19 GB (four `model.safetensors` shards with the LoRA already merged in, plus a
243 MB `joint_head.safetensors` decision head). That is too big for a normal GitHub push and this repo does not
use Git LFS, so the weights are **not** here. They live in Unsloth Studio's output folder on the Mac:

| Version | Unsloth output folder (`~/.unsloth/studio/outputs/`) | Model id for the Decision API |
|---|---|---|
| v2 | `unsloth_Qwen3.5-9B__project-startsit-v2-decision-qwen35-9b_1796615512` | `clef-ft:unsloth_Qwen3.5-9B__project-startsit-v2-decision-qwen35-9b_1796615512` |
| v3 | `unsloth_Qwen3.5-9B__project-startsit-v3-2026w09-qwen35-9b_1796848714` | `clef-ft:unsloth_Qwen3.5-9B__project-startsit-v3-2026w09-qwen35-9b_1796848714` |

What is here, per version:

- `unsloth_decision_config.json`, `joint_head_config.json`: copied from the output folder (decision layout,
  calibration temperatures, Studio's own held-out accuracy and calibration error, head shape).
- `training_metrics.csv`: per-step training loss, eval loss, learning rate and gradient norm from Studio's run history.
- `train_config.json` (v3): the settings the run was started with. v2's is `../train_v2_decision.json`.

To rebuild a model: rebuild the data (`bash startsit.sh rebuild`), then `bash train_v2.sh` (v2) or
`bash retrain.sh now` (v3 cards). Test results are in `../eval_wk10-13_2026-12-09/` and the main README, section 10.
