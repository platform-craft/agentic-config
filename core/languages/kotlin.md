# Kotlin language pack

Applies when `.agentic/agentic.toml` lists `kotlin`. The profile names the Kotlin version, the build tool, and the check, format, and analyzer commands. Arrow items apply when the build depends on `arrow-core`. Otherwise the profile names the typed-error type, and the pack never adds Arrow. Gradle items apply when the build is Gradle. A check runs module-scoped first, by full Gradle path, then on the whole build.

## Idioms (first-draft expectations)

- A closed set is an `enum class` when no case carries data. Otherwise it is a sealed hierarchy with one `data class` or `data object` per case. An expected failure is a case of a sealed error type, never an exception. An error case carries the minimum payload its caller needs.
- `error`, `require`, and `check` mark programmer errors. They crash and are never caught.
- A `when` over a sealed type or enum is exhaustive with no `else` branch. A string discriminator becomes a sealed type.
- Data is `val`, `data class`, and `copy`. A `var` on a class holds only lifecycle bookkeeping.
- Domain IDs are `@JvmInline value class`. A raw `String` or `Long` identifier in new code is a finding.
- `!!` is a defect. Use `?.` or `?:`, `requireNotNull` for a programmer error, and the typed error for an expected one (`ensureNotNull` with Arrow).
- `T?` is the optional value. Arrow `Option` appears only when `None` and `Some(null)` must differ.
- `kotlin.Result` and `runCatching` wrap exceptions only and never carry a typed error.
- An adapter catches a named exception type, never `Exception`, `Throwable`, or an unfiltered catch. It returns or raises a distinct typed error.
- Public async APIs are `suspend fun`, never a public `Future` or `CompletableFuture`. Blocking work runs under `Dispatchers.IO` or a caller-supplied dispatcher.
- A catch of `Exception` or `Throwable` rethrows `CancellationException` before any other handling. `runCatching` around a suspend call counts as such a catch.
- `runBlocking` appears only at an entry point. Coroutines call `delay`, never `Thread.sleep`.
- A function that returns `Flow` returns a cold flow. Hot fan-out uses `SharedFlow` with explicit replay and overflow, or `StateFlow` for state.
- In a multiplatform module, `commonMain` imports no `java.*` type and no JVM-only library, and uses `kotlin.time`, not `java.time`. The plan names the source set of each new file. The implementer stops when it does not.
- With kotlinx.serialization, wire types are `@Serializable data class` or closed sealed hierarchies with `@SerialName` discriminators.
- A file over about 150 lines that mixes concerns splits.
- The package path matches the folder path. Segments are lowercase and group files by concern, such as `records/`, `constants/`, and `verticles/`. A wire or record type the profile or plan versions sits under a `v1/` style segment. An existing layout is not reshuffled unless the plan names it.
- The version catalog, Gradle plugins, `buildSrc/`, and convention plugins change only when the plan names the change.
- An existing-library survey (FLOW **Existing tools first**) checks the version catalog first and covers every multiplatform target the module builds.

## Typed errors with Arrow (pragmatic functional)

- With Arrow, an expected failure is raised through `Raise` or returned as `Either`.
- A boundary returns `Either<E, A>` or runs in `Raise<E>` as an extension receiver. With context parameters enabled, it may take `context(raise: Raise<E>)` instead and imports Arrow's `arrow.core.raise.context` functions.
- Failing steps compose in one `either { }` block with `bind()`. Chained `flatMap` over `Either` is a finding.
- `ensure` and `ensureNotNull` check a condition and raise the error case. They replace an `if` that throws.
- `mapLeft` or `withError` lifts a module's error into the caller's error type at the call site.
- Validation of user input collects every error with `zipOrAccumulate` or `mapOrAccumulate` into a `NonEmptyList`.
- `NonEmptyList` replaces `List` where the type promises at least one element.
- An adapter uses Arrow `catch({ ... }) { e: IOException -> raise(...) }` or `Either.catchOrThrow`, which rethrow cancellation.
- Keep it pragmatic. Optics, hand-rolled typeclasses, and `Effect` wrappers appear only when the repository already uses them.

## Review items

- A `class` where `data class` would do.
- With Arrow, `runCatching` or a `Throwable` catch around `bind()` or `raise`. It swallows the raised error.
- `runBlocking` on an event-loop thread. It blocks the loop.
- A log message interpolated outside the logger's lazy lambda or placeholders. The message then builds before the level check.
- A race claimed from a suspension point alone. A suspension without concurrent access is not a race.

## Security items

- A coordinate outside the version catalog, or a loose pin: `+`, a range, `latest.release`, or `-SNAPSHOT` outside the build's own group.
- A change to the build's `group`, unless the plan names it. An own-group `-SNAPSHOT` resolves only from a repository restricted to that group.
- A group ID that differs from the publisher's documented coordinates.
- `mavenLocal()`, a new repository or mirror, a plugin-repository change, a repository reordering, or a removed content filter, unless the plan names them.
- An `http` repository or `isAllowInsecureProtocol`.
- Build-time code that downloads, spawns a process (`providers.exec`, `ExecOperations`, `ProcessBuilder`), or evaluates anything. This covers `*.gradle.kts`, `*.gradle`, `settings.gradle.kts`, `buildSrc/`, convention plugins, included builds, init scripts, and `gradle.properties`, where any JVM argument, `java.home`, or proxy change counts.
- A new Gradle plugin, or a new KSP or kapt annotation processor.
- Regenerating `verification-metadata.xml` or `gradle.lockfile` (`-M`, `--write-verification-metadata`, `--write-locks`, `--update-locks`, and each one with one dash or two) unless the plan names it.
- A wrapper `distributionUrl` off `services.gradle.org`, or without a matching `distributionSha256Sum`. A `gradle-wrapper.jar`, `gradlew`, or `gradlew.bat` that differs from the official wrapper for that version. A toolchain version or resolver change, reviewed as a download.
- With kotlinx.serialization: open polymorphism or `Any` in a wire type. A polymorphic default deserializer counts as open polymorphism. Untrusted input decoded without a size and depth bound. `ignoreUnknownKeys` or `isLenient` without a stated reason.
- Kotlin source built from outside data with string templates or `String.format`. A KotlinPoet emitter uses `%N` for names and `%S` for strings. It uses `%L` only for trusted code or literals. `%P` takes only trusted template parts.
