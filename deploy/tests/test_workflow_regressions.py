"""Include the portable four-stage checks in the deployment suite run by CI."""
import shutil
import subprocess
import sys
import unittest
from pathlib import Path


class WorkflowRegressionTest(unittest.TestCase):
    def test_portable_workflow(self):
        checker = Path(__file__).resolve().parents[1] / 'check_workflow.py'
        subprocess.run([sys.executable, '-B', str(checker)], check=True)


    @unittest.skipUnless(shutil.which('node'), 'Node is optional on a media workstation')
    def test_stage04_browser_controls(self):
        test = Path(__file__).resolve().parents[2]/'tests/test_finish_relink.js'
        subprocess.run(['node', str(test)], check=True)

    @unittest.skipUnless(shutil.which('node'), 'Node is optional on a media workstation')
    def test_landscape_choice_dialog(self):
        test = Path(__file__).resolve().parents[2]/'tests/test_media_choice.js'
        subprocess.run(['node', str(test)], check=True)
