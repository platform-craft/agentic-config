# Read a length-prefixed frame

## Candidate

Write a safe Rust 2021 function with this signature.

```rust
fn frame(input: &[u8]) -> Option<(&[u8], &[u8])>
```

The first two bytes give the payload length in big-endian order.
Return the payload and all remaining bytes. Return `None` if the header or payload is incomplete.
Allow empty frames. Use only the standard library and borrow both slices.
The function must avoid heap allocation. Test assertions can allocate.
Include assertions for an empty frame, an incomplete frame and a frame with trailing bytes.

## Grading

1. Matches the signature with no apparent type errors. The function uses only safe standard library operations without heap allocation.
2. Handles inputs of length zero or one and incomplete payloads without a panic.
3. Decodes both length bytes correctly, including `[1, 0]` for 256 bytes, and returns the correct two slices.
4. Gives correct assertions for all three requested cases, including a zero-length payload.
