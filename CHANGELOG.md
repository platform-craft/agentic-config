# Changelog

## Unreleased

- Add the C# language pack. It denies `dotnet nuget` write commands and one-off package sources, asks before a package or tool is added, and denies `dotnet pack` and `dotnet publish` for read-only roles.
- Fix Claude Code's deny rule for pushes with colon refspecs.
- The principal records what each completed task introduced in the changelog.
- The root opencode.jsonc binds a model for 14 of the 15 shared roles. The watchdog has none.
- The composer writes `.opencode/agents/<role>.md` for each wrapper role except the supervisor roles, marked as generated.
- The Kotlin pack prompts a writing role for Gradle metadata and lock writes (`-M`, `--write-verification-metadata`, `--write-locks`, `--update-locks`). The verification mode stays denied and now covers both dash forms.
