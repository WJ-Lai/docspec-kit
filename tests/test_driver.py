import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

class Dsh(unittest.TestCase):
    def test_confirmation_required(self):
        from docspec.driver import run
        with patch('subprocess.run') as proc, self.assertRaises(ValueError):
            run('sensitive', confirm=False)
        proc.assert_not_called()

    @unittest.skipIf(os.name=='nt','fake executable is POSIX')
    def test_stdin_read_only_no_echo_on_failure_or_truncation(self):
        from docspec.driver import run
        with tempfile.TemporaryDirectory() as root:
            bin=Path(root)/'dsh'
            bin.write_text("""#!/usr/bin/env python3
import sys,os
assert 'headless' in sys.argv and 'read-only' in sys.argv and sys.argv[-1]=='-'
assert not os.listdir('.')
content=sys.stdin.read()
if content=='failure':
    sys.stderr.write('SECRET')
    sys.exit(12)
if content != 'empty':
    print(content)
""",encoding='utf8')
            bin.chmod(stat.S_IRWXU)
            with patch.dict(os.environ,{'PATH':root+os.pathsep+os.environ['PATH']}):
                self.assertEqual(run('无 shell $(false)',confirm=True).strip(),'无 shell $(false)')
                for text in ('failure','empty'):
                    with self.assertRaises(ValueError) as error:
                        run(text,confirm=True)
                    self.assertNotIn('SECRET',str(error.exception))
