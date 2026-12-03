# Lab 3 Writeup - Binary Search Tree (BST)

**Course**: Data Structures and Algorithms
**Student**: Riya Menon, Roll No. NIT24CS047
**Date**: 29 October

## Aim
To implement a binary search tree supporting insert, search, delete and inorder traversal, and to observe how tree height affects performance.

*Note to self: a BST is NOT the same as binary search on an array. Binary search works on a sorted array; a binary search tree is a linked data structure that stores keys in a way that makes searching similar to binary search.*

## BST property
For every node, all keys in the left subtree are smaller and all keys in the right subtree are larger. No duplicates in our implementation.

## Operations implemented
- **insert(key)**: walk down comparing with each node, attach the new node at the first empty spot.
- **search(key)**: same walk, return True if found.
- **inorder()**: left, node, right. Prints keys in sorted order, which is a neat way to check correctness.
- **delete(key)**: three cases
  1. leaf: just remove
  2. one child: replace the node with its child
  3. two children: replace with inorder successor (smallest key in right subtree), then delete that successor

## Observations
| Insert order | Height for 7 keys | Notes |
|---|---|---|
| 50, 30, 70, 20, 40, 60, 80 | 3 | perfectly balanced |
| 10, 20, 30, 40, 50, 60, 70 | 7 | degenerates into a linked list! |

For sorted input the BST becomes a chain, so search is O(n). For a balanced tree, search is O(log n). This is why self-balancing trees (AVL, red-black) exist, which we will study next semester.

## Time complexity
- Average case: O(log n) for insert, search, delete
- Worst case: O(n) for a skewed tree
- Space: O(n)

## Conclusion
The BST is simple and powerful, but its performance depends on the insertion order. Writing delete() was the trickiest part, with the two-children case causing three bugs before it worked.

## Viva questions to prepare
- What is the inorder traversal of a BST?
- Min and max of a BST? (leftmost and rightmost nodes)
- Why can recursion make search elegant here?
