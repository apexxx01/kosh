# DSA Assignment 2 - Problems on Recursion and Sorting

Submitted on portal: 7 Oct (after the extension, thank you Prof!)

## Problems
1. Write a function to compute the sum of digits of a number using recursion.
2. Print all subsets of a set of n elements.
3. Merge sort on a list of strings, sorted by length first, then alphabetically.
4. Count inversions in an array (modified merge sort).

## My approach
### Q1
Base case n < 10 returns n. Otherwise return n % 10 + f(n // 10). Easy.

### Q2
For each element: either include it or exclude it, and recurse on the rest. Results in 2^n subsets so the running time is exponential, nothing we can do about it.

### Q4 (the hard one)
While merging, if the element from the right half is smaller than the one in the left half, then ALL remaining elements in the left half form inversions with it. So count += (mid - i + 1). Total O(n log n). Took me 2 evenings to understand this one.

## Test cases I tried
- empty list
- single element
- all equal elements
- already sorted and reverse sorted
- 10,000 random numbers (just to check that the speed is fine)

## Things I want to improve
- Write cleaner variable names (I used `x`, `y`, `tmp2`...)
- Add docstrings
- Ask TA why my Q2 solution returns the empty subset twice

Grade received: 17/20. Comment: "good analysis, add more test cases".
