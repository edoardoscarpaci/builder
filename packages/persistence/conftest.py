# conftest.py at the package root anchors pytest's rootdir to this package,
# preventing test module name collisions across packages in the monorepo.
# Each package's tests/ directory is treated as an isolated namespace.
