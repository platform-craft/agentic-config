## Decision discipline

The rule against growth. Drafting loops add a capability per turn unless something outside the loop says no.

- **Budget**: one decision, at most one diagram, the line budget in the brief. An idea that does not fit gets one backlog line. The principal routes that line under Gate 4. The draft does not argue it.
- **Items to remove** are `architect-reviewer`'s primary output. The list names each capability, abstraction, or mechanic in a draft or plan that lacks a citation. A citation is the user's verbatim words, or a record the user accepted, by its path. The verdict is **BLOCK** while the list is non-empty, however good the extra material is. This holds for decisions and features, but contained fixes and trivial features (**Principal method** step 3) are exempt. Well-reasoned additions are the failure this gate exists to catch.
- **In-file refactor**: a refactor that FLOW **Pragmatic functional programming** calls for needs no citation when it stays inside files the change already touches. This exception does not cover a change to a module's public shape (FLOW **Existing tools first**).
- **Citation table**: the principal's scope gate. It has one row per capability, with the brief line it satisfies or the backlog entry it moved to. The principal adds no row that has neither a brief line nor a backlog entry. Disagreements between `architect` and `architect-reviewer` go to the user as named questions.
- **One bounded revision**: allow one. Then return to the user with the decision, the required and optional split, and the remaining blockers. This stops a drafting loop.
- **Where work goes**: deferred work goes to the deferred-work tracker the profile names, with activation criteria. Delivery dependencies and blockers go there too, as items the user tracks.
- Issues are filed only under Gate 4. Issues on the repository host are the recommended default. A backlog file is the fallback.
- Open questions go to the owning record, on its branch until the user decides it. A sentence with no destination is not a deliverable. It gets lost.
- **Authority**: reviewer `APPROVE` means the draft fits its brief. It does not accept the decision. It does not authorize implementation. Both stay with the user.
