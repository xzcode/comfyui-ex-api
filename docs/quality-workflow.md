# Quality workflow: paid image API + subscription vision

## Setup (local ComfyUI)

Install requirements in the ComfyUI Python environment. Retain the existing config.local.json for image requests. Use the account manager from the plugin directory:

    python ex_auth.py login --account default
    python ex_auth.py models --account default

Select a model supporting images and structured outputs. For plan-only use, review https://chatgpt.com/settings/usage and turn off credit use after plan limits. There is no automatic switch to API-key mode.

## First verification

Load Image -> EX AI Image Quality Check -> Preview Any (passed, score or issues_json).

Use known-good and defective images before generating new images. Connect the original prompt and set the review rules. Scores are not objective measurements. Ensure network/authorization failure stops execution. Verify the model supports the strict JSON schema.

## Generation and one repair

1. EX OpenAI Image Generate creates the first image with API Key.
2. Its IMAGE output feeds EX AI Image Quality Check (review 1). Use ChatGPT OAuth, a verified account and model. Connect the original generation prompt.
3. EX OpenAI Image Edit receives the first image and review 1's repair_prompt. Convert the prompt widget to an input if needed.
4. Connect review 1's passed BOOLEAN to a **lazy** If/Else Switch: true selects the original image, false selects the Edit result. Do not connect the Edit node directly to an independent Preview/Save output, or it may execute even when not selected.
5. Review the selected candidate again (review 2), using the original requirements. Route only a passed candidate to final storage; failed candidates belong in a distinct rejected folder. If the installed ComfyUI version supports a lazy value switch on the filename prefix, select the prefix with review 2's BOOLEAN (e.g. approved/hero or rejected/hero) and connect the selected image and prefix to one Save Image. Otherwise use a verified conditional-output mechanism. Do not route rejected images to approved outputs.

For full regeneration instead of repair, use a second Generate node with the original prompt plus corrective instructions and a different run_nonce. To avoid infinite generation, start with a finite maximum of two retries, using lazy branches. Recheck after each retry and keep only accepted candidates in the approved directory. Do not connect a feedback wire directly to an earlier node; use ComfyUI's supported loop mechanism or a finite unrolled graph.

This is a wiring guide, not a tested importable workflow. Conditional node names and widget-to-input conversion may differ by ComfyUI release. Live graph and model behavior need testing.