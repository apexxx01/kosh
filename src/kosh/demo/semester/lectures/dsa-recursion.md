# DSA Lecture 5 - Recursion

*Prof. Anita Deshpande. Notes taken in a hurry, will clean up before midterm*

## What is recursion?
Recursion is when a function calls itself on a smaller version of the same problem. Every recursion needs:
- a **base case** (when to stop)
- a **recursive case** (reduce the problem and call yourself)

If the base case is missing, you get infinite recursion and a stack overflow. Prof showed us the Python `RecursionError` live, it was funny.

## Classic examples
### Factorial
`fact(n) = n * fact(n-1)`, base case `fact(0) = 1`.

### Fibonacci
`fib(n) = fib(n-1) + fib(n-2)`, base cases `fib(0)=0`, `fib(1)=1`.
The naive recursion is exponential, O(2^n), because it recomputes the same subproblems. Fix: memoization (store results) -> O(n).

### Sum of digits, power, reverse a string
All follow the same recursion pattern: handle the smallest case, trust recursion for the rest.

## The call stack
- Each recursive call gets its own stack frame (parameters, local variables, return address).
- Frames are popped when the base case returns.
- Deep recursion = lots of memory. Python's default limit is about 1000 frames.

## Thinking recursively
1. Define what the function returns for the *smallest* input.
2. Assume recursion works for size n-1 (the "leap of faith").
3. Combine the answer for n-1 with the current element.

## Tower of Hanoi
Move n disks from A to C using B: move n-1 to B, move the biggest to C, move n-1 from B to C. T(n) = 2T(n-1) + 1, which gives 2^n - 1 moves. Recursion makes this a 5-line program, the iterative one is a nightmare.

## Recursion vs iteration
- Recursion is cleaner for trees, divide and conquer, backtracking.
- Iteration is faster and uses less memory.
- Tail recursion can be turned into a loop (Python does NOT do this optimisation).

## Backtracking preview
Try a choice, recurse, undo the choice. We can prune branches that cannot lead to a solution (e.g. N-Queens), which saves a huge amount of running time.

## Midterm checklist
- [ ] Write recursion for sum of array
- [ ] Trace fib(5) call tree
- [ ] Recursion for binary search (ties to lecture 4)
- [ ] Recursion tree method for T(n) = 2T(n/2) + n (merge sort, next lecture)
