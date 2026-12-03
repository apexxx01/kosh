# Discrete Math Lecture 6 - Mathematical Induction

## The domino idea
To prove a statement P(n) for all natural numbers n >= 1:
1. **Base case**: prove P(1) is true (first domino falls).
2. **Inductive step**: assume P(k) is true for some k (the *inductive hypothesis*), and prove P(k+1).

If both hold, P(n) is true for all n.

## Example 1: sum of first n numbers
Claim: 1 + 2 + ... + n = n(n+1)/2.
- Base: n = 1, LHS = 1, RHS = 1(2)/2 = 1. OK.
- Step: assume true for k. Then 1 + ... + k + (k+1) = k(k+1)/2 + (k+1) = (k+1)(k+2)/2. This is the formula for k+1. Done.

## Example 2: powers of 2
Claim: 2^n > n for all n >= 1.
- Base: 2^1 = 2 > 1.
- Step: 2^(k+1) = 2 * 2^k > 2k >= k + 1 (since k >= 1). Done.

## Example 3: divisibility
Claim: n^3 - n is divisible by 3.
Write n^3 - n = (n-1) n (n+1), a product of three consecutive integers, one of which must be a multiple of 3. (Induction also works, but this way is faster.)

## Strong induction
Assume P(j) for ALL j <= k, then prove P(k+1). Useful when the next case depends on several earlier ones, e.g. every integer > 1 is a product of primes.

## Link to computer science
- Proving that a recursive algorithm is correct is basically induction. The base case of the recursion = base case of the proof.
- Proving the loop invariant for binary search or merge sort uses the same idea.

## Common mistakes
- Forgetting the base case (then you can "prove" anything, like all horses are the same colour).
- Using the claim for k+1 inside the proof of k+1 (circular).
- Not stating the inductive hypothesis clearly. Prof gives 0 for that.

## Practice
Prove 1^2 + 2^2 + ... + n^2 = n(n+1)(2n+1)/6. Try this before tutorial on Thursday.
