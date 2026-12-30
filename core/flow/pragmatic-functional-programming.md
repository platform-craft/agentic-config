## Pragmatic functional programming

This section states the code shape that every design, change, and review aims for. It keeps the logic functional and leaves the edges in the native style. The language packs and the profile give the idiom and the libraries for each language.

### Model the domain first

- Choose the data model before the storage and the logic. Later features then build on it.
- Use one type for one concept. Adapt it at the edge, because near copies drift apart.
- Give each identifier, validated value, and closed set of cases its own type. An illegal state then does not compile.
- Parse raw input once, at the edge. The type then proves that the value is valid.
- Handle every case of a closed set. Use no catch-all, so a new case breaks the build.

### Errors are values

- Return a failure that the caller can act on as a typed value. The signature then shows it.
- Where the language pack allows it, a named exception type that the caller must handle also counts.
- Otherwise, throw only for a bug, or at the one boundary that turns an error into a response.
- Chain fallible steps in the native form of the language, so the steps read in order.

### Pure core, imperative shell

- Keep data immutable. A change returns a new value.
- Keep decisions and transforms in pure functions. Keep I/O, lifecycle, and coordination at the edge.
- Where state changes over time, model each change as an event. A pure function then returns the new state.
- Transform collections with map, filter, and fold. Use a loop for effects, streaming, or speed.
- Mutation inside one function is fine when no caller can see it.
- Give each shared mutable value one stated owner. Every change then has one path.

### Data apart from behaviour

- Records hold data. Extension functions or trait implementations hold behaviour.
- Put an operation on the type whose data it reads. The call site then states the intent.
- Name each needed capability in the signature. The compiler then checks it.
- Compose functions and small types. Do not use inheritance to share behaviour.
- Do not choose behaviour with a chain of runtime type checks. Use a closed set or a generated table.

### One home for each intent

- Group code by domain in folders and namespaces. The path then says what the code does.
- Give each file one intent.
- Split a module that collects unrelated functions. Give it one file per part, named `{module}.{part}.{ext}`.
- When the language forbids dots in a module name, use a `{module}/` folder with one file per part.
- Move repeated logic into one central module or set of extension functions. One fix then reaches every caller.
- Name a repeated literal once. A word that names a state is a case of a closed type.

### Generate what can drift

- Generate code that mirrors a contract which can change without an edit here, such as a database schema.
- Write by hand what this repository decides itself, because the compiler already checks it.
- A new generator is a new concept. The design names it before anyone writes it.

### Where the style yields

- Write framework, lifecycle, and library interop code in the idiom of that framework.
- Convert to the domain types at the first opportunity.
- Do not copy a shape from another language. Use the native form.

### Refactoring

Refactor when it makes the result much simpler. The scope still comes from the brief.

- The architect searches for repeated or tangled code before designing. The plan names each extraction, its new home, and its files.
- A new module needs the user's approval. The architect flags it to the principal with the reason. The principal discusses it with the user. It enters the plan only after the user approves, and the brief quotes that approval.
- A new module is a new named home for logic that other code calls. A new shared extensions file is one.
- A part file from a split is not a new module. The plan still names the split.
- An implementer who finds the need for a new module stops and reports it the same way.
- The implementer refactors only code that the change must touch, inside the files the brief names, within the growth limit.
- The implementer never refactors where the brief excludes it or FLOW **Existing tools first** forbids it.
- A refactor that needs another file is a stop. Report the files, the gain, and the estimated lines.
- A refactor that makes the change too large ships first, as its own pull request (FLOW **Pull request series**).
- Old code that the diff does not touch or spread is a `FOLLOW-UP`, not a blocker.

### Worked example

Two handlers each read an order, check raw strings, change the status in place, and save it. The design makes these changes:

1. An `OrderId` type and a closed set of statuses replace the raw strings.
2. One pure function takes the order and an event. It returns the new order or a typed error.
3. Each handler parses its input, calls that function, then saves the order or reports the error.

The status rules now have one home, and a test needs only an order and an event.
