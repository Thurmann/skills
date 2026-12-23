# slack-bridge-core

Shared code for the fix-code Slack bridges: Slack Socket Mode protocol, the durable SQLite queue and outbox, the coding runner and its providers (Claude Code, Codex, Gemini CLI, opencode), Git and repository routing, configuration, the CLI, and cloud deployment scripts.

Nothing runs from this directory on its own. Three variants consume it: [personal](../slack-fix-code-personal-bridge/README.md) (local `gh` login), [personal cloud](../slack-fix-code-personal-cloud-bridge/README.md) (token file on a VM) and [company](../slack-fix-code-company-bridge/README.md) (GitHub App tokens, Vertex AI or Foundry).

The cloud deployment files (systemd template, cloud-init, Azure provisioning, secret fetching) are in `deploy/`; see [`deploy/README.md`](deploy/README.md). Layout, the core/variant profile split, modules, how to add a variant and the rules core follows are in the [technical specification](../../Tech_Spec.md#slack-bridge-core), in particular [core and variant profiles](../../Tech_Spec.md#core-and-variant-profiles) and [adding a variant](../../Tech_Spec.md#adding-a-variant).

## Tests

```bash
npm test     # node --test test/*.test.js
npm run check
```

Core tests are slow because many create disposable Git repositories and fake runners. `npm run check` syntax-checks `src/` and runs `bash -n` on the deploy scripts.
