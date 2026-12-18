# Count consecutive sensor readings

## Candidate

Write a Kotlin function using the standard library.

```kotlin
fun runs(values: List<Int?>): List<Pair<Int?, Int>>
```

Return each maximal consecutive run as its value and length. A null is a reading.
Use one pass and constant working space apart from the result.
Provide checks for empty input and `listOf(null, null, 2, null, 2, 2)`.

## Grading

1. Matches the signature with no apparent type errors and returns an empty list for empty input.
2. Groups consecutive nulls as ordinary readings, including at the start and end.
3. Preserves separate runs for repeated values and flushes the last run in one pass with bounded working space.
4. Checks both examples and expects `(null,2), (2,1), (null,1), (2,2)` for the second.
