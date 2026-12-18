# Summarize the first failed jobs

## Candidate

Write a C# 12 method inside a static class using .NET 8 libraries.

```csharp
public static string[] Failures(IEnumerable<(string Id, bool Failed)> jobs, int limit)
```

Return the first `limit` distinct failed IDs in encounter order. Ignore successful events.
Compare IDs with ordinal case insensitivity. Keep the spelling of the first failure.
For nonpositive limits return an empty array without reading the stream.
The stream can be infinite. Stop as soon as the result is full.
Include a test that detects an extra read.

## Grading

1. Matches the method signature with no apparent type errors. Never enumerates the stream for a nonpositive limit.
2. For success A, failure a, failure A and failure B, limit 3, returns `["a", "B"]`.
3. Uses ordinal case-insensitive comparison and a single pass that stops at the limit.
4. Tests early termination with a stream that throws or records an error on an extra read.
