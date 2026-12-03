## Existing tools first

Re-implementing a capability an existing dependency or tool already provides is never an incidental detail. This covers a standard, parser, protocol, schema engine, migration tool, serialization format, query language, cryptography primitive, or any subsystem whose job a maintained tool does. A replacement adds code to own and test, and a maintained tool already covers it.

- **Stop and report** when a dependency seems to lack a feature. Give the gap and its evidence: docs, source, or a failing minimal case. List the options in this order: configure it, use a documented extension point, contribute upstream, replace it.
- Wrapping an adopted library, or working around it in the caller, needs that report with a cited gap.
- Fix a gap in a first-party library in that library. Never work around it. A workaround hides the gap from every other caller.
- Building a replacement needs an existing-library survey (supported platforms, current dependencies, maintained candidates, licensing, why reuse fails) and a **separately approved brief**. A survey result does not authorize adding a dependency.
- No re-architecture: do not change a module's shape unless the brief names it or the user approves it. A shape change spreads beyond the task.
