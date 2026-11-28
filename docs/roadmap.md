# BlueClaw Roadmap

Upcoming work only. Released changes belong in [CHANGELOG.md](../CHANGELOG.md). Remove completed milestones from this roadmap when they ship.

## Planned (unversioned)

Assign versions when concrete use cases and scope justify the added complexity.

### Subagent support

Delegate focused tasks to subagents with their own tools and memory while keeping the parent responsible for user communication. Delegated work should inherit the same isolation boundary and remain inspectable alongside the parent run.

### Multi-Channel Runtime

Extend BlueClaw to additional messaging channels with consistent authentication, conversation routing, and persistence. Add Slack and Discord integrations and adapt the existing Telegram bridge to the shared channel interface.

---

## Explicitly Deferred

| Feature | Reason |
|---|---|
| Task scheduling | Can be a skill, not core |
| Browser automation | Can be an MCP server, not core |
| OpenTelemetry export | No current need; revisit when external observability is required |
