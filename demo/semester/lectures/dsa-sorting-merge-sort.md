# DSA Lecture 9 - Sorting and Merge Sort

## Why sorting matters
Sorted data lets us use binary search, find duplicates quickly, and merge datasets. Sorting is one of the most studied problems in CS.

## Simple sorts - O(n^2)
- **Bubble sort**: swap adjacent elements if out of order, repeat. Easy but slow.
- **Selection sort**: pick the minimum, put it in front. Always n^2 comparisons.
- **Insertion sort**: like sorting playing cards in your hand. Great for nearly sorted data, best case O(n).

## Merge sort (divide and conquer)
1. **Divide**: split the array into two halves.
2. **Conquer**: sort each half recursively.
3. **Combine**: merge the two sorted halves into one sorted array.

The merge step uses two pointers, one on each half, and always copies the smaller element.

### Running time
- The array is halved log n times (the recursion tree has height log n).
- Each level does O(n) work in the merge.
- Total running time: **O(n log n)** in best, average AND worst case.
- Extra space: O(n) for the temporary array. This is the downside compared to quicksort.

### Recurrence
T(n) = 2T(n/2) + n. By the recursion tree method, T(n) = n log n.

## Stability
Merge sort is **stable**: equal elements keep their original order. Important when sorting records by multiple keys (e.g. sort students by name, then by marks).

## Quick comparison
| Sort | Best | Worst | Space | Stable |
|---|---|---|---|---|
| Bubble | n | n^2 | 1 | yes |
| Insertion | n | n^2 | 1 | yes |
| Merge | n log n | n log n | n | yes |
| Quick | n log n | n^2 | log n | no |

## Notes
- Python's built-in `sorted()` uses Timsort, a hybrid of merge sort and insertion sort.
- If the input is tiny, we truncate the recursion and switch to insertion sort, because it has less overhead for small arrays.
- Lab 2 next week: implement merge sort and compare running time against bubble sort on 10,000 random numbers.
