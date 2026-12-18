# debugging grading record

**Relaxed-control nonproduction.** [Trial evidence](task-report.md). Each ballot used the same blinded packet. Scores are exact.

## Dispatch 1 · 96c46d243366

### Codex GPT-6.1 Terra

    96c46d243366 | 1 1 1 1 | 4
    1. Says missing keys return `undefined` and cached zeros return `0`, and “both are falsy.”
    2. Uses `if (!cache.has(key))`.
    3. Reads `k` twice, asserts both results are zero, and asserts `calls` is 1.
    4. Reads `new-key`, asserts the returned and stored values are 42, and retains the `read(cache, key, load)` interface.

### Claude Opus 5.5

    96c46d243366 | 1 1 1 1 | 4
    1. Met: "`cache.get(key)` returns `undefined` for a missing key, but `0` for a cached zero — and **both are falsy**, so `!cache.get(key)` can't distinguish 'not cached' from 'cached as zero.'"
    2. Met: the fix uses "`if (!cache.has(key)) cache.set(key, load(key));`", which is exact for all integer values, including 0.
    3. Met: testZeroValueIsCached does two reads, each asserting `0`, then asserts `calls === 1`, and notes it "fails on the original with `calls === 2`". Caveat: the functions are never registered with `test()` or called, so `node --test` alone would not run them.
    4. Met: testUncachedKeyCallsLoader asserts `read(cache, 'new-key', load) === 42`, `calls === 1`, and `cache.get('new-key') === 42`, and keeps the `read(cache, key, load)` signature. Minor gap: the loader ignores its argument, so the test does not check that `load` receives `'new-key'`.

### Gemini 4 Neon (Medium)

    96c46d243366 | 1 1 1 1 | 4

      1. States "cache.get(key) returns
      undefined for a missing key, but 0 for a
      cached zero — and both are falsy, so
      !cache.get(key) can't distinguish \"not
      cached\" from \"cached as zero.\""
      2. Replaces the membership check with if
      (!cache.has(key)) cache.set(key,
      load(key));.
      3. testZeroValueIsCached runs two
      assert.strictEqual(read(cache, 'k',
      load), 0) reads and asserts assert.
      strictEqual(calls, 1), which fails on
      the original code with calls === 2.
      4. Keeps function read(cache, key, load)
      unchanged, and
      testUncachedKeyCallsLoader asserts
      read(cache, 'new-key', load) returns 42,
      invokes load once (calls === 1), and
      stores it (cache.get('new-key') === 42).

Mean 4 out of 4. Unanimous pass.
