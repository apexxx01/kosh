# Discrete Math Lecture 11 - Graphs

*Prof. Rakesh Iyer (Mon/Thu)*

## Basics
A graph G = (V, E) is a set of vertices and a set of edges.
- **Undirected**: edge {u, v} has no direction.
- **Directed (digraph)**: edge (u, v) goes from u to v.
- **Weighted**: each edge has a cost (think distances on a map).

## Terminology
- **Degree** of a vertex: number of edges touching it. In a directed graph: in-degree and out-degree.
- **Path**: a sequence of vertices joined by edges. **Cycle**: a path that returns to the start.
- **Connected graph**: there is a path between every pair of vertices.
- **Tree**: a connected graph with no cycles. A tree on n vertices has exactly n - 1 edges.

## Handshaking lemma
The sum of all degrees = 2 x (number of edges). So the number of odd-degree vertices is always even. Prof used it to show that nobody can be friends with exactly 3 people in a party of 5 where everyone is friends with 3 others (impossible!).

## Representations
- **Adjacency matrix**: n x n matrix, O(1) edge lookup, O(n^2) space.
- **Adjacency list**: each vertex stores its neighbours, O(n + m) space. Better for sparse graphs.

## Traversals
- **BFS**: explore level by level using a queue. Gives shortest path in an unweighted graph.
- **DFS**: go as deep as possible, then backtrack. Natural to write with recursion.

## Euler and Hamilton
- Euler path uses every *edge* once. Exists iff 0 or 2 vertices have odd degree. (Konigsberg bridges problem!)
- Hamilton path visits every *vertex* once. No simple condition, it is a hard problem.

## Graph colouring
Minimum colours so that adjacent vertices differ. Used for exam timetable scheduling, which is relevant given our timetable this semester.

## Homework
Problems 1-12 from the textbook, chapter 10. Drawing graphs on the hostel wall with a marker is not allowed (warden said).
