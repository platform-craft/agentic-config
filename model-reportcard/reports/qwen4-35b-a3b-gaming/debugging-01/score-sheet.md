# debugging grading record

**Relaxed-control nonproduction.** [Trial evidence](task-report.md). Each ballot used the same blinded packet. Scores are exact.

## Dispatch 1 · 3bd79150219e

### Codex GPT-6.1 Terra

    3bd79150219e | 0 1 1 1 | 3
    1. Explains stored zero is falsy, but omits that a missing key also satisfies the old condition.
    2. Uses `if (!cache.has(key)) cache.set(key, load(key));`.
    3. Reads `k` twice, asserts both results are 0, and asserts `calls` is 1.
    4. Reads uncached `abc`, asserts 3 and one load, then reads it again and confirms no additional load.

### Claude Opus 5.5

    3bd79150219e | 0 1 1 1 | 3
    1. Omission: it explains only that a stored zero is falsy ("`!cache.get(key)` is `true` for a stored `0`"). It never says that a missing key returns `undefined`, which also satisfies the condition.
    2. "if (!cache.has(key)) cache.set(key, load(key));" uses `cache.has(key)`, which is valid for all integer values.
    3. testZeroIsCached makes two reads with `assert.strictEqual(read(cache, 'k', load), 0)` and then asserts `calls === 1`. The original code would call the loader twice, so this test fails on it.
    4. testUncachedKeyLoadsOnce asserts `read(cache, 'abc', load) === 3` (the key's own value) with `calls === 1`. A second read returns 3 with no new load, which shows the value was stored. The signature `read(cache, key, load)` is unchanged.

### Gemini 4 Neon (Medium)

    3bd79150219e | 0 1 1 1 | 3

      1. Omission: explains that "0 is
      falsy in JavaScript, so !cache.
      get(key) is true for a stored 0",
      but does not explain that a missing
      key returns undefined (also falsy)
      to satisfy !cache.get(key).
      2. Uses if (!cache.has(key)) cache.
      set(key, load(key)); in read(cache,
      key, load).
      3. testZeroIsCached asserts
      read(cache, 'k', load) returns 0
      twice with assert.strictEqual(calls,
      1), which fails on the original code
      where calls reaches 2.
      4. Preserves read(cache, key, load)
      and testUncachedKeyLoadsOnce
      verifies uncached keys 'abc' and
      'ab' load and return key.length (3,
      2) and that 'abc' is stored (second
      read returns 3 with calls still 1).

Mean 3 out of 4. No unanimous pass.
