# DSA Lecture 7 - Linked Lists

## Why not arrays?
Arrays give O(1) random access but inserting in the middle costs O(n) because everything shifts. Linked lists give O(1) insertion *if you already have the node*, but no random access.

## Node structure
Each node has `data` and `next`. The list is just a pointer to the `head`.

```
class Node:
    def __init__(self, data):
        self.data = data
        self.next = None
```

## Types
- **Singly linked list**: next pointer only
- **Doubly linked list**: next and prev, easier delete, more memory
- **Circular linked list**: last node points back to head (used in round robin scheduling, OS course next year)

## Operations and complexity
| Operation | Singly LL | Array |
|---|---|---|
| Access i-th | O(n) | O(1) |
| Insert at head | O(1) | O(n) |
| Insert at tail | O(n) or O(1) with tail pointer | O(1) amortized |
| Delete a given node | O(n) to find | O(n) |
| Search | O(n) | O(n) |

## Traversal
Start at head, loop `while cur is not None`, move `cur = cur.next`. Running time is O(n).

## Reversing a list
Use three pointers: prev, cur, next. At each step, point cur.next to prev, then advance all three. Prof drew this with colored chalk, my diagram is below (not really, I will redraw it).

## Floyd's cycle detection
Slow pointer moves 1 step, fast pointer moves 2 steps. If they ever meet, there is a cycle. Famous interview question, senior Karan bhaiya said this one is asked in almost every internship test.

## Things to practise
- Reverse a linked list (iterative AND recursive)
- Find the middle node (slow/fast pointers)
- Merge two sorted linked lists (this is the "merge" step of merge sort!)
- Remove the n-th node from the end

## Tip
Always draw boxes and arrows before coding. Most bugs are lost pointers: if you overwrite `cur.next` before saving it, the rest of the list is gone forever.
