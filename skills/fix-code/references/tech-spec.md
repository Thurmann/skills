# Technical specification (Tech_Spec.md)

Every change keeps the repository's technical specification current. The spec is a committed file, `Tech_Spec.md`, at the repository root. It is project documentation, not a task record: commit it on the task branch with the change it describes. A file the repository already uses for this purpose under another name or path (stated in its instructions or README) counts as the spec; update it rather than adding a second one.

## When

- **Missing:** create `Tech_Spec.md` in the same task, covering the whole repository as described below, not only the change.
- **Present:** update every part the change affects: the overview, the changed features' chapters, new or removed features, file lists, interfaces, and data formats. Remove statements the change made false.
- **No spec-level effect** (for example a color or copy tweak that changes no logic, interface, or file layout): leave the spec unchanged, and say so in the PR and the report.

The spec is written from the code as it is on the task branch. Verify claims against the code; never describe intended behavior that the code does not implement.

## Content

The spec gives a developer what they need to understand the code fully, and nothing more. Keep it concise and to the point: describe important logic, rules, invariants, and edge cases, but do not narrate every branch or `if` statement, and do not paste code beyond short signatures or data examples.

1. **Overview** (technical/coding repositories): every feature in one or two lines each; the architecture and main components; the data flow through the application, from inputs and entry points through processing to storage and outputs; and how it sends data to and receives data from other components and external systems (APIs, services, queues, files, databases, CLIs), with protocols and data formats. A small diagram (Mermaid or ASCII) is welcome when it makes the flow clearer than prose.
2. **One chapter per feature:** its purpose, its behavior and important logic, its interfaces (public functions, endpoints, commands, events, configuration), the data it reads and writes, its dependencies on other features, and a short list of its relevant files (paths with a few words each). On first creation in a large repository, features the change does not touch may get a brief chapter (purpose, interfaces, files) to be expanded when a later change touches them; the features the change touches get full chapters.
3. **Cross-cutting topics** only where the repository has them: configuration and environment, persistence and schemas, error handling, security, build/test/deploy.

For a repository without application code (documentation, content, or configuration), the overview describes the repository's structure and how its parts relate, instead of a data flow.

## README and other docs

Do not duplicate documentation. The README stays the entry point for users (purpose, installation, usage) and links to `Tech_Spec.md` for technical detail. When the README (or another doc) already holds technical detail that belongs in the spec, move it into the spec and leave a link in its place; keep user-facing content where it is. Where a separate document is the better home for a deep topic (for example a deployment guide), the spec summarizes the topic in a line and links to that document instead of repeating it.

## Verification

Before the final commit, reread the spec's changed parts against the diff: every changed feature, interface, data flow, and file path is described correctly, the file lists point at files that exist, and the links resolve. In Medium and Advanced the coordinator owns the spec (implementers report their units' interface and file changes for it); when a reviewer runs, it checks the spec against the code as part of the diff.
