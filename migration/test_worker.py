"""Offline extraction, execution and cleanup tests. Only the test launcher is invoked."""
import argparse
import base64
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import build_tool

PROBE = r'''
import sys
def block_registry(event, args):
    if event.startswith('winreg.'):
        raise AssertionError(event)
sys.addaudithook(block_registry)
import ctypes, sqlite3, zlib, hashlib, os
import migration, migration_refs, migration_windows, environment
from pathlib import Path
assert sys.version_info[:3] == (3, 12, 10)
assert sys.flags.isolated and sys.flags.dont_write_bytecode and sys.flags.utf8_mode
assert Path(sys.executable).parent == Path.cwd()
assert environment.home() == Path(os.environ['EXPECTED_HOME'])
assert all(Path(p).parent == Path.cwd() or Path(p) == Path.cwd() for p in sys.path)
assert Path(migration.__file__).parent == Path.cwd()
assert set(migration_windows.MIGRATION_VERSIONS) == {'2.0.31', '2.0.32'}
assert sqlite3.connect(':memory:').execute('SELECT 40 + 2').fetchone() == (42,)
assert zlib.decompress(zlib.compress(b'example')) == b'example'
assert hashlib.sha256(b'example').hexdigest().startswith('50d858')
# Invalid input must fail before any user-specific action. Importing the worker
# instead of taking the app's real mutexes keeps this test independent of Studio.
assert migration.main() == 1
print('已验证')
'''

HARNESS = r'''
using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using S3Studio;

class Probe
{
    static void Test(bool extra)
    {
        string root;
        using (var worker = new Worker())
        {
            var info = worker.StartInfo();
            root = info.WorkingDirectory;
            if (!root.StartsWith(Path.GetTempPath(), StringComparison.OrdinalIgnoreCase) ||
                !info.CreateNoWindow || info.UseShellExecute || !info.RedirectStandardError ||
                !info.RedirectStandardInput || !info.RedirectStandardOutput ||
                info.FileName != Path.Combine(root, "python.exe") ||
                info.Arguments != "-I -B -X utf8 migration.pyc") throw new Exception("Wrong startup");
            if (!File.Exists(Path.Combine(root, "LICENSE.txt")) ||
                !File.Exists(Path.Combine(root, "S3Studio-LICENSE.txt"))) throw new Exception("Missing license");
            if (extra)
            {
                File.WriteAllText(Path.Combine(root, "foreign"), "keep");
                try { worker.StartInfo(); throw new Exception("Unexpected file accepted"); }
                catch (IOException) { }
            }
            else
            {
                info.Arguments = "-I -B -X utf8 -c \"import base64;exec(base64.b64decode('PROBE_DATA'))\"";
                using (var p = Process.Start(info))
                {
                    var stderr = p.StandardError.ReadToEndAsync();
                    var stdout = p.StandardOutput.ReadToEndAsync();
                    var bytes = Encoding.UTF8.GetBytes("{}\n");
                    p.StandardInput.BaseStream.Write(bytes, 0, bytes.Length);
                    p.StandardInput.Close();
                    if (!p.WaitForExit(15000) || p.ExitCode != 0 || stderr.Result.Length > 0 ||
                        !stdout.Result.Contains("\"error\"") || !stdout.Result.Contains("已验证"))
                        throw new Exception("Worker probe failed " + stderr.Result + stdout.Result);
                }
            }
        }
        if (extra)
        {
            string path = Path.Combine(root, "foreign");
            if (File.ReadAllText(path) != "keep" || Directory.GetFileSystemEntries(root).Length != 1)
                throw new Exception("Foreign file changed or payload leaked");
            File.Delete(path);
            Directory.Delete(root);
        }
        if (Directory.Exists(root)) throw new Exception("Directory leaked");
    }

    static int Main(string[] args)
    {
        try
        {
            Test(false);
            Test(true);
            if (args.Length != 0) throw new Exception("Corrupted archive accepted");
            Console.WriteLine("PASS packaged interpreter, migration modules, sqlite, hash, UTF-8 and cleanup");
            return 0;
        }
        catch (InvalidDataException)
        {
            if (args.Length == 0) throw;
            Console.WriteLine("PASS damaged worker rejected");
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine(error);
            return 1;
        }
    }
}
'''


def test(public, out):
    if out.is_relative_to(public):
        raise ValueError('Tests require a private directory outside the stage')
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        scratch = work / '隔离测试'
        scratch.mkdir()
        env = dict(os.environ, TMP=str(scratch), TEMP=str(scratch),
                   S3STUDIO2_HOME=str(work / 'private'), EXPECTED_HOME=str(work / 'private'))
        archive = build_tool.package(public, work)
        shutil.rmtree(work / 'files')
        probe = work / 'Probe.cs'
        probe.write_text(HARNESS.replace('PROBE_DATA', base64.b64encode(PROBE.encode()).decode()), encoding='utf8')
        for damaged in (False, True):
            if damaged:
                with archive.open('ab') as file:
                    file.write(b'changed')
            exe = work / 'Probe.exe'
            build_tool.compile_program(public, work, exe, 'Probe', [probe], 'exe')
            subprocess.run([exe, *(['damaged'] if damaged else [])], cwd=work, env=env, timeout=30, check=True)
            if any(scratch.iterdir()) or (work / 'private').exists():
                raise AssertionError('Unexpected temp or profile files')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('public', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    test(args.public.resolve(), args.out.resolve())
