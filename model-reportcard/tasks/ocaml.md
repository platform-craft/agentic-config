# Split a list at the first matching value

## Candidate

Write a tail-recursive OCaml function using only the standard library.

```ocaml
val split : ('a -> bool) -> 'a list -> 'a list * 'a list
```

Return the prefix before the first match and the original suffix starting at the match.
If nothing matches, return the whole list and an empty suffix.
Use linear time. Evaluate the predicate once per visited element. Stop at the first match.
Include assertions for a match after at least two elements and for no match.

## Grading

1. Matches the polymorphic signature with no apparent type errors. Preserves prefix order, including for no match.
2. Returns the original suffix including the matching element, even when the head matches.
3. Uses tail recursion with linear work and stops predicate evaluation at the first match.
4. Includes correct assertions for both requested cases with a prefix of at least two elements in the matching case.
