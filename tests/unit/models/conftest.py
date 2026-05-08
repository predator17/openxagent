"""TDD Red phase: skip test files for unimplemented models.

Remove entries from collect_ignore_glob as each module is implemented
in Step 2 (Green phase). Remove this entire file once all modules are done.
"""

collect_ignore_glob = [
    "test_analyst.py",
    "test_critic.py",
    "test_errors.py",
    "test_publisher.py",
    "test_research.py",
    "test_routing.py",
    "test_safety.py",
    "test_scout.py",
    "test_user.py",
    "test_visual.py",
    "test_writer.py",
]
