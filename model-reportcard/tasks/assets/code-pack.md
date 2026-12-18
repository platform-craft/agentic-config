# Fictional queue client

The paths below start at the fictional repository root. Line 1 starts at the first line of each code block.

## `src/send.js`

The parser for `queue send` accepts only the optional `--attempts N` flag.
It passes a number to `send` or calls it without arguments. Unknown flags exit with status 2 before sending.

```js
import { canRetry } from "./retry.js";
import { sendOnce } from "./transport.js";
export function send(limit = 3) {
  if (!Number.isInteger(limit) || limit < 1 || limit > 5) return 2;
  for (let count = 1; ; count++) {
    const status = sendOnce();
    if (status !== "temporary" || !canRetry(count, limit)) return status;
  }
}
```

The existing transport `sendOnce` returns `success`, `temporary` or `permanent`.

## `src/retry.js`

```js
import { isPositiveSafeInteger } from "./numbers.js";
class RetryPolicy {
  allows(count, limit) {
    return isPositiveSafeInteger(count) && isPositiveSafeInteger(limit) && count < limit;
  }
}
export function canRetry(count, limit) {
  return new RetryPolicy().allows(count, limit);
}
```

Only `canRetry` uses the class. The helper accepts positive safe integers only.

## Verification records

- V1. `queue send --attempts 2` sees a temporary failure then success. The transport receives two calls.
- V2. `queue send --attempts 0` exits with status 2. The transport receives no calls.
- V3. Unit tests cover equal limits and invalid arguments in both positions of `canRetry`.
