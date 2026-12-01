"""Shipped example hook scripts — real external commands per context-package §7.

Each module reads a JSON hook event on stdin and returns a verdict via exit code
(2 = block, stderr = reason) + optional JSON stdout. They are ordinary programs
runnable as ``python -m lab.heddle.runs.hook_scripts.<name>``; :mod:`lab.heddle.runs.hooks` wires them
into a :class:`~heddle.hooks.HookRegistry`.
"""
