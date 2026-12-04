# Changelog

## 0.2.0-preview (M5–M7)

- Global local account sidebar, browser OAuth sign-in, logout, API aliases, model discovery and selection.
- Bounded quality workflow generator using native lazy ComfySwitchNode, with edit/regenerate alternatives and approved/rejected output routing.
- CSV/JSON manifest runner with dry run, durable journal, resume and explicit paid execution.
- Offline regression tests for lazy branch semantics, local route guards and recovery without duplicate submissions.
- No Gemini, extra service, database, or usage accounting.

Preview: live OAuth, account eligibility, frontend integration and real ComfyUI execution remain acceptance tasks; mock tests do not establish real provider support.

CI release gate: real upstream ComfyUI CPU execution with a local mock provider tests early acceptance, one repair, and bounded rejection. This does not test real OAuth or browser frontend. The private GitHub pre-release is created only after offline and runtime smoke jobs pass.
