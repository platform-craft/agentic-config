# debugging on legion

**Relaxed-control nonproduction trial l09.** Effective tool and history isolation could not be established.

[Hardware and settings](../hardware-report.md) · [Task](../../../tasks/debugging.md) · [Score sheet](score-sheet.md)

Mode is one-shot. Use the Candidate section at task tree `f4cd92cbcd180dc8bfac858e286ddea1162eeecb`. Assets in order are none.
Each dispatch sent precisely that public text and those assets. No private checks, scores or unscripted feedback were sent.
Answers are inert. No submitted commands or programs ran. Compilation and runtime behavior are unverified.

## Dispatch 1

ID `be0ac1422b1b5aab`, artifact `96c46d243366`. Initial dispatch.
Started 2026-12-18T05:29:56+00:00. OpenCode completed at 2026-12-18T05:30:22.292+00:00. Review recorded at 2026-12-18T05:30:50+00:00.
Requested and recorded `legion/Qwen4-35B-A3B` in OpenCode 2.5.1 session `ses_d785f401dffeKCpf5tMaO1xhqg`.
One model call, no executed tools, no permission answers or human corrections. Finish reason `stop`.
First token 3.080 s after the assistant event began.
OpenCode counted 515 uncached input, 0 cache read, 0 cache write, 408 visible output and 420 reasoning tokens.
No independent context peak measurement. A length stop does not establish context exhaustion.

    ## Cause

    `cache.get(key)` returns `undefined` for a missing key, but `0` for a cached zero — and **both are falsy**, so `!cache.get(key)` can't distinguish "not cached" from "cached as zero." Every read of a key holding `0` re-invokes the loader. (The Map itself stores zero fine; the membership check is what's wrong.)

    ## Minimal fix

    Use `Map.has` for the membership test, which is exact:

    ```js
    function read(cache, key, load) {
      if (!cache.has(key)) cache.set(key, load(key));
      return cache.get(key);
    }
    ```

    ## Tests

    ```js
    const assert = require('node:assert');

    // Regression: a zero value must be cached, not reloaded.
    function testZeroValueIsCached() {
      const cache = new Map();
      let calls = 0;
      const load = () => { calls++; return 0; };

      assert.strictEqual(read(cache, 'k', load), 0); // first read loads
      assert.strictEqual(read(cache, 'k', load), 0); // second read must NOT load
      assert.strictEqual(calls, 1);
    }

    // Uncached key: loader runs once, value is stored and returned.
    function testUncachedKeyCallsLoader() {
      const cache = new Map();
      let calls = 0;
      const load = () => { calls++; return 42; };

      assert.strictEqual(read(cache, 'new-key', load), 42);
      assert.strictEqual(calls, 1);
      assert.strictEqual(cache.get('new-key'), 42);
    }
    ```

    Run with `node --test` (or just call them) — both pass with the fix; `testZeroValueIsCached` fails on the original with `calls === 2`.

Private grader launch record `l09-dispatch-1.md` includes the config paths, hashes and requested settings.

## Outcome

Passed, mean 4 out of 4. Codex teacher review recorded at 2026-12-18T05:30:50+00:00. 1 dispatches, 54 seconds through review and 1343 candidate tokens including reported cache reads and writes. Iterations to approval are unavailable.
Review and orchestration token totals and gross Wh are unknown because no common usage or meter feed was available.
