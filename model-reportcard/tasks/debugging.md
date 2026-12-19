# Locate the stale cache entry

Dimension: one-off
## Candidate

A JavaScript cache stores integer values, including zero. Keys are strings.
The loader is synchronous. Two reads of the same key call the loader twice when it returns zero.

```js
function read(cache, key, load) {
  if (!cache.get(key)) cache.set(key, load(key));
  return cache.get(key);
}
```

The caller supplies a Map. Explain the cause and return a minimal corrected function.
Give a regression test that counts loader calls and a test for an uncached key.

## Grading

1. Explains how a cached zero and a missing key both satisfy the old condition.
2. Tests membership with `cache.has(key)` or an equivalent valid for all integer values.
3. Shows two reads returning zero with exactly one load, which fails on the original code.
4. Checks that a missing key loads its own value, stores it and returns it without changing the public interface.
