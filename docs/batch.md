# Batch production

Run ComfyUI locally (loopback only). Use the same installed plugin version and Python environment. Confirm one real image generation and one vision review before large batches. CSV uses columns id,prompt; JSON uses an array of objects with id and prompt. Asset IDs must contain only ASCII letters, digits, hyphen and underscore, and must be unique.

Example (dry run, no API requests):

    python ex_batch.py examples/assets.csv --journal jobs/heroes.json --review-model YOUR_VISION_MODEL

When you have reviewed the maximum request count, explicitly add --execute:

    python ex_batch.py examples/assets.csv --journal jobs/heroes.json --review-model YOUR_VISION_MODEL --execute

The default is sequential: one complete ComfyUI graph per asset. Two retries means at most three image calls and three vision calls per asset. Approved and rejected outputs are separated by the native Save Image node into output/approved and output/rejected. Names include the asset ID and unique run nonce. These outputs are RGB; use a separate alpha-preserving workflow if transparency is required.

Use --redo regenerate for regeneration rather than edits, --retries 0..10, --pass-score 0..100, --rules-file rules.txt, --review-auth "API Key" if explicitly desired, and account/model options. Use --help for all switches. No automatic billing fallback. Subscription and credit permissions are determined by OpenAI account settings.

The journal is written atomically before submission and after each transition. Run the exact same command again to resume. Completed approved/rejected entries are skipped (the journal records completion, not ongoing existence of the saved files). Pending jobs are reconciled against local history/queue by unique ID and nonce. If history has been cleared or an interrupted paid request has uncertain status, the runner stops rather than automatically sending another paid request. A failed job must be investigated manually; to retry it intentionally create a new manifest/journal for that asset after checking prior output and usage. No mid-graph checkpointing or cancellation of already sent jobs is promised. Do not edit the journal manually or run multiple independent journals for the same assets unless you intend separate charges.

This is a local client of ComfyUI's existing /prompt, /queue and /history routes; no additional service or DB. A dry run validates every job and estimates maximum request counts, not prices. The batch is intentionally sequential for conservative rate-limit and cost behavior. Parallel scheduling is not included.