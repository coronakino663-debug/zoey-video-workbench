"""Include the portable four-stage checks in the deployment suite run by CI."""
import subprocess
import sys
import unittest
from pathlib import Path


class WorkflowRegressionTest(unittest.TestCase):
    def test_portable_workflow(self):
        checker = Path(__file__).resolve().parents[1] / 'check_workflow.py'
        subprocess.run([sys.executable, '-B', str(checker)], check=True)
