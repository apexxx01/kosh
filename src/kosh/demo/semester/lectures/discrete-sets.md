# Discrete Math Lecture 2 - Sets

## Definitions
A set is an unordered collection of distinct objects. Written with braces: A = {1, 2, 3}.
- x in A: x is an element of A
- Empty set: {} or the empty-set symbol
- Universal set U: everything we are talking about

## Subsets
A is a subset of B if every element of A is in B. A set with n elements has **2^n subsets** (the power set). Example: {a, b} has 4 subsets: {}, {a}, {b}, {a, b}.

## Operations
- **Union** A or B: elements in A or B or both
- **Intersection** A and B: elements in both
- **Difference** A - B: in A but not in B
- **Complement**: everything in U not in A

## De Morgan's laws
- complement of (A union B) = complement(A) intersect complement(B)
- complement of (A intersect B) = complement(A) union complement(B)

## Venn diagram example
In a class of 60, 35 like cricket, 28 like football, 10 like both. How many like neither?
|C union F| = 35 + 28 - 10 = 53, so 60 - 53 = 7 like neither. (Inclusion-exclusion principle.)

## Cartesian product
A x B = all ordered pairs (a, b). |A x B| = |A| * |B|. Relations are subsets of A x B, coming in the next lecture.

## Cardinality
- Finite sets: just count.
- Countable infinite: natural numbers, integers, even rationals (!)
- Uncountable: real numbers, shown by Cantor's diagonal argument. Mind blown.

## Python connection
Python `set` supports `|`, `&`, `-` for union, intersection, difference. Membership checking is O(1) on average thanks to hashing.

## Tutorial problems
Q1-Q8 from sheet 1. Q6 (power set of a 4-element set) is easy once you know 2^4 = 16.
