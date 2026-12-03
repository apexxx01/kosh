# DSA Lecture 4 - Binary Search

*Prof. Anita Deshpande, Tuesday 9 AM, Room C-204*

## The idea
Binary search finds an element in a **sorted** array by repeatedly cutting the search range in half. If the array is not sorted, binary search is useless (Prof said this three times, so it will be in the exam).

## Algorithm
1. Keep two pointers: `low = 0`, `high = n - 1`.
2. Compute `mid = low + (high - low) / 2` (not `(low + high) / 2`, that can overflow in C/Java).
3. If `a[mid] == target` return mid.
4. If `a[mid] < target`, search the right half: `low = mid + 1`.
5. Otherwise search the left half: `high = mid - 1`.
6. If `low > high`, the target is not present.

## Example
Array: 2, 5, 8, 12, 16, 23, 38, 56, 72, 91. Target = 23.
- low=0, high=9, mid=4 -> 16 < 23, go right
- low=5, high=9, mid=7 -> 56 > 23, go left
- low=5, high=6, mid=5 -> 23, found!

Only 3 comparisons for 10 elements. Linear search would have taken 6.

## Running time
- Each step halves the range, so the running time is **O(log n)**.
- For 1,000,000 elements, around 20 comparisons. Wow.
- Space: O(1) for the iterative version, O(log n) stack for the recursive version.

## Common mistakes (from the board)
- Off-by-one: `high = n` vs `high = n - 1`, and `<` vs `<=` in the loop condition.
- Infinite loop when writing `low = mid` instead of `mid + 1`.
- Forgetting that duplicates exist -> lower_bound / upper_bound variants.

## Variants to remember
- First occurrence / last occurrence of a duplicate value
- Binary search on the *answer* (e.g. smallest capacity such that something works)
- Rotated sorted array (will be in tutorial sheet 3)

## Doubts
- Why does mid use `low + (high - low)/2`? -> overflow, ask TA about the exact int limit
- Is binary search the same as a binary search tree? NO. BST is a data structure, binary search is an algorithm. Related idea though (see lab 3).
