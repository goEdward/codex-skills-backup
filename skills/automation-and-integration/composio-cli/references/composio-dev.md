# Composio Dev

Load this file only when the user explicitly needs developer-project workflows. Do not lead with `composio dev` for ordinary top-level CLI usage.

## Use `dev init` To Bind A Directory

Use `composio dev init` when the user wants to attach the current directory to a developer project.

```bash
composio dev init
```

If later commands complain about missing developer project context, come back to `dev init`.

## Inspect Toolkits And Versions

Use toolkit commands to inspect developer-scoped capabilities:

```bash
composio dev toolkits list
composio dev toolkits info github
composio dev toolkits search "email"
composio dev toolkits version github
```

## Manage Auth Configs

Use auth-config commands when the user is configuring developer-project authentication behavior:

```bash
composio dev auth-configs list
```

## Manage Connected Accounts

Use developer connected-account commands when the user is working with developer-project users or auth-config-specific flows.

Top-level `composio link` is consumer-only. Use `dev connected-accounts link` for developer-project flows.

```bash
composio dev connected-accounts link github
composio dev connected-accounts list
```

## Claude Agent SDK 0.9.2 Shared Connections Migration

Use this section when the user explicitly asks about `@composio/claude-agent-sdk`, Shared Connections, `session.authorize()`, or `connectedAccounts.link()` changes.

GitHub released `@composio/claude-agent-sdk@0.9.2` on May 13, 2026. Its patch notes say the package updated dependencies, including `@composio/core@0.10.0`, and the linked core change namespaces Shared-connection SDK surfaces under `experimental`.

What changed for SDK callers:

- `connectedAccounts.link()` no longer takes top-level `accountType` or `aclConfigForShared` for Shared connections.
- `session.authorize()` also moves those Shared-connection options under `experimental`.
- `connectedAccounts.updateAcl()` moved off the class to a top-level `experimental_updateAcl(composio, id, opts)` export.
- `connectedAccounts.list({ accountType: "SHARED" })` is now a supported filter for listing Shared connections.

Migration example:

```typescript
// before
await composio.connectedAccounts.link("user_id", "auth_config_id", {
  accountType: "SHARED",
  aclConfigForShared: { allowAllUsers: true },
});

await composio.connectedAccounts.updateAcl("ca_abc", {
  allowAllUsers: true,
});

await session.authorize("github", {
  accountType: "SHARED",
  aclConfigForShared: { allowAllUsers: true },
});

// after
await composio.connectedAccounts.link("user_id", "auth_config_id", {
  experimental: {
    accountType: "SHARED",
    aclConfigForShared: { allowAllUsers: true },
  },
});

await experimental_updateAcl(composio, "ca_abc", {
  allowAllUsers: true,
});

await session.authorize("github", {
  experimental: {
    accountType: "SHARED",
    aclConfigForShared: { allowAllUsers: true },
  },
});

const shared = await composio.connectedAccounts.list({
  accountType: "SHARED",
  userIds: ["user_creator"],
});
```

Keep this scoped correctly:

- This is an SDK migration, not a change to basic top-level CLI commands like `composio execute` or `composio link`.
- If the user only wants end-user CLI help, return to the top-level workflow instead of staying in SDK migration detail.

## Work With Triggers

Use trigger commands when the user is creating, inspecting, or listening to developer-project triggers.

```bash
composio dev listen --json --max-events 5
composio dev triggers list
composio dev triggers info AGENT_MAIL_NEW_EMAIL_TRIGGER
```

## Inspect Logs

Use logs when the user is debugging tool executions or trigger deliveries inside a developer project.

```bash
composio dev logs tools
composio dev logs triggers
```

## Switch Or Inspect Org And Project Context

Use these commands when the user needs to confirm or change the active developer scope:

If the user only wants to connect and execute tools as an end user, return to the top-level workflow instead of staying in `composio dev`.

```bash
composio dev orgs list
composio dev projects list
```
