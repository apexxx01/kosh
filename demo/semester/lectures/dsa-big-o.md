# DSA Lecture 2 - Big-O and Time Complexity

## Why analyse algorithms?
Two programs can solve the same problem, but one finishes in a second and the other in an hour. We want a way to compare algorithms that does not depend on the laptop, the language, or the weather.

## Big-O in plain words
Big-O describes how the **running time grows** as the input size n grows. We ignore constants and lower-order terms.
- 3n + 10 -> O(n)
- 5n^2 + 100n + 7 -> O(n^2)

It is an *upper bound*. Prof also introduced Omega (lower bound) and Theta (tight bound) but said we will mostly use Big-O.

## Common growth rates (fast to slow)
1. O(1) - constant (array access)
2. O(log n) - logarithmic (binary search)
3. O(n) - linear (scan a list)
4. O(n log n) - merge sort
5. O(n^2) - nested loops, bubble sort
6. O(2^n) - naive recursion for Fibonacci
7. O(n!) - trying all permutations

## Rules of thumb
- A single loop over n items: O(n).
- Two nested loops over n: O(n^2).
- A loop that halves the input each time: O(log n).
- Sequential blocks add up: O(n) + O(n^2) = O(n^2).

## Worked example
```
for i in range(n):
    for j in range(i):
        print(i, j)
```
The inner loop runs 0 + 1 + 2 + ... + (n-1) = n(n-1)/2 times, so O(n^2).

## Best, worst, average case
- Linear search: best O(1), worst O(n).
- Always state which case you mean in the exam, otherwise you lose marks.

## Space complexity
Same idea but for memory. Recursion uses stack space: depth d means O(d) extra memory.

## Practical remark
Prof's rule: if n is 10^5 you need roughly O(n log n) or better; for n up to 1000, O(n^2) is OK. Do not truncate the decimals in an answer like 2.5 n^2 and say 2 n^2, constants vanish only inside Big-O.

## Revision to-do
- Solve 10 problems from tutorial sheet 1
- Compare running time of the two prime-checking functions from the lab
