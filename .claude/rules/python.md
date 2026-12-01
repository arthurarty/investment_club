# Python

- Never define a function inside another function (no nested `def`, and no named helper closures). Define it at module level, or as a method/staticmethod on the class if it belongs there, and pass any needed values as arguments.
- Avoid assigning lambdas to names inside functions for the same reason.
