#!/usr/bin/env python3
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / 'norma'

# Intercept the first read of a later declared input after the marker appears,
# and edit an earlier input before allowing that read to complete.
INTERPOSER = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <stdio.h>
#include <limits.h>

static void maybe_race(int fd) {
  static int fired;
  const char *marker = getenv("NORMA_RACE_READY");
  const char *later = getenv("NORMA_RACE_LATER");
  const char *earlier = getenv("NORMA_RACE_EARLIER");
  const char *done = getenv("NORMA_RACE_DONE");
  if (!fired && marker && later && earlier && done && access(marker, F_OK) == 0) {
    char path[PATH_MAX];
#ifdef __APPLE__
    int ok = fcntl(fd, F_GETPATH, path) == 0;
#else
    char proc[64];
    snprintf(proc, sizeof proc, "/proc/self/fd/%d", fd);
    ssize_t n = readlink(proc, path, sizeof path - 1);
    int ok = n >= 0;
    if (ok) path[n] = '\0';
#endif
    if (ok && strcmp(path, later) == 0) {
      fired = 1;
      int out = open(earlier, O_WRONLY | O_TRUNC);
      if (out >= 0) {
        const char *changed = "module Demo\nlet value : bool = false\n";
        ssize_t written = write(out, changed, strlen(changed));
        close(out);
        if (written == (ssize_t)strlen(changed)) {
          int signal = open(done, O_WRONLY | O_CREAT | O_TRUNC, 0600);
          if (signal >= 0) close(signal);
        }
      }
    }
  }
}

#ifdef __APPLE__
static ssize_t hooked_read(int fd, void *buf, size_t size) {
  maybe_race(fd);
  return read(fd, buf, size);
}

__attribute__((used)) static struct { const void *replacement; const void *original; }
interpose[] __attribute__((section("__DATA,__interpose"))) = {
  { (const void *)hooked_read, (const void *)read }
};
#else
__attribute__((constructor))
static void clear_preload(void) { unsetenv("LD_PRELOAD"); }

ssize_t read(int fd, void *buf, size_t size) {
  static ssize_t (*real_read)(int, void *, size_t);
  if (!real_read) real_read = dlsym(RTLD_NEXT, "read");
  maybe_race(fd);
  return real_read(fd, buf, size);
}

ssize_t __read_chk(int fd, void *buf, size_t nbytes, size_t buflen) {
  static ssize_t (*real_read_chk)(int, void *, size_t, size_t);
  if (!real_read_chk) real_read_chk = dlsym(RTLD_NEXT, "__read_chk");
  maybe_race(fd);
  return real_read_chk(fd, buf, nbytes, buflen);
}
#endif
'''


class ProjectSnapshotRace(unittest.TestCase):
    def check_snapshot_race(self, initial):
        if sys.platform != 'darwin' and not sys.platform.startswith('linux'):
            self.skipTest('read interposition requires macOS or Linux')
        cc = shutil.which('cc')
        if not cc:
            self.skipTest('C compiler required for deterministic read interposition')
        with tempfile.TemporaryDirectory(prefix='norma-race-') as tmp:
            base = Path(tmp).resolve()
            root, tools = base / 'project', base / 'tools'
            root.mkdir()
            tools.mkdir()
            (root / 'dune-project').write_text('(lang dune 3.11)\n')
            (root / 'dune').write_text('; controlled by the test Dune wrapper\n')
            earlier, later = root / 'Demo.fst', root / 'later.dat'
            earlier.write_text('module Demo\nlet value : bool = true\n')
            later.write_text('later input\n')
            (root / 'norma-project.json').write_text(json.dumps({
                'version': 1,
                'inputs': ['Demo.fst', 'later.dat', 'dune', 'dune-project'],
                'verification': [{'source': 'Demo.fst', 'target': 'Demo.fst.checked',
                                  'policy': 'report_assumes_error'}],
                'native': ['consumer.cma'],
            }))
            marker, done = tools / 'ready', tools / 'changed'
            dune = tools / 'dune'
            dune.write_text('''#!/bin/sh
set -eu
mkdir -p _build/default
: > "_build/default/$2"
if [ "$2" = consumer.cma ]; then : > "$NORMA_RACE_READY"; fi
''')
            dune.chmod(0o755)
            fstar = tools / 'fstar.exe'
            fstar.write_text('#!/bin/sh\nexit 0\n')
            fstar.chmod(0o755)
            source, library = tools / 'race.c', tools / 'race.so'
            source.write_text(INTERPOSER)
            flags = ['-dynamiclib'] if sys.platform == 'darwin' else ['-shared', '-fPIC']
            subprocess.run([cc, *flags, '-o', str(library), str(source),
                            *([] if sys.platform == 'darwin' else ['-ldl'])],
                           check=True, capture_output=True, text=True)
            env = os.environ.copy()
            env.update({
                'PATH': str(tools) + os.pathsep + env.get('PATH', ''),
                'NORMA_TRUSTED_ROOT': str(root),
                'FSTAR': str(fstar),
                'NORMA_RACE_READY': str(marker),
                'NORMA_RACE_DONE': str(done),
                'NORMA_RACE_EARLIER': str(earlier),
                'NORMA_RACE_LATER': str(later),
                ('DYLD_INSERT_LIBRARIES' if sys.platform == 'darwin' else 'LD_PRELOAD'): str(library),
            })
            if initial:
                marker.touch()
            result = subprocess.run([str(CLI), 'check', '--json'], cwd=root, env=env,
                                    text=True, capture_output=True, timeout=30)
            self.assertTrue(done.exists(), f'read hook did not edit the earlier input (exit {result.returncode}): ' + result.stdout + result.stderr)
            self.assertIn('false', earlier.read_text())
            report = json.loads(result.stdout)
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertEqual(report['verdict'], 'stale', result.stdout + result.stderr)
            self.assertTrue(report['retryable'])
            if initial:
                self.assertEqual([s['verdict'] for s in report['stages']], ['skipped', 'skipped'])
                self.assertFalse((root / '_build').exists())
            else:
                self.assertEqual([s['verdict'] for s in report['stages']], ['accepted', 'accepted'])

    def test_edit_of_already_read_input_during_initial_snapshot_is_stale(self):
        self.check_snapshot_race(initial=True)

    def test_edit_of_already_read_input_during_final_snapshot_is_stale(self):
        self.check_snapshot_race(initial=False)


if __name__ == '__main__':
    unittest.main()
