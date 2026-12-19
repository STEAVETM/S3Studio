// Compile with the desktop host sources using /main:S3Studio.DiskReserveTests.
// Run through test_disk_reserve.py so the Windows user profile is never touched.
using System;
using System.IO;

namespace S3Studio
{
    static class DiskReserveTests
    {
        static void Assert(bool ok)
        {
            if (!ok) throw new Exception("Disk reserve assertion failed");
        }

        static void Blocked(Action action)
        {
            try { action(); }
            catch (DiskSpaceException ex) { Assert(ex.Message.Contains("GB")); return; }
            throw new Exception("Expected low-space protection");
        }

        static void Main(string[] args)
        {
            string home = Environment.GetEnvironmentVariable("S3STUDIO2_HOME");
            Assert(home == Program.Home && Path.GetFileName(home).StartsWith("S3Reserve-"));
            var saved = Settings.Load();
            var devices = new[] {
                new AnalysisChoice { id = "gpu:0", name = "GPU 0 · A" },
                new AnalysisChoice { id = "gpu:1", name = "GPU 1 · B" },
                new AnalysisChoice { id = "cpu", name = "CPU" }
            };
            Assert(AnalysisChoice.Resolve(devices,null)==0);
            Assert(AnalysisChoice.Resolve(devices,"gpu:1")==1);
            Assert(AnalysisChoice.Resolve(devices,"cpu")==2);
            Assert(AnalysisChoice.Resolve(devices,"gpu:2")==2);
            Assert(AnalysisChoice.Resolve(new[]{devices[2]},"gpu:0")==0);
            Assert(!Settings.ValidDevice("gpu:01") && !Settings.ValidDevice("gpu:-1") &&
                   !Settings.ValidDevice("gpu:1\n") && !Settings.ValidDevice("GPU 0"));
            int expected = Int32.Parse(args[0]);
            Assert(saved.diskReserveGB == expected && Settings.ReadReserve() == expected);
            const ulong gb = 1UL << 30;
            DiskSpace.Check(home, 0, 0);
            DiskSpace.Check(home, 8 * gb, 8);
            Blocked(() => DiskSpace.Check(home, 8 * gb - 1, 8));

            if (args.Length == 1) return;
            if (args[1] == "blocked")
            {
                var project = Path.Combine(home, "existing.s3proj");
                new Request { Project = project }.Validate();
                var create = new Request { Create = true, Project = Path.Combine(home, "new", "new.s3proj") };
                Blocked(create.Validate);
                Assert(!Directory.Exists(Path.Combine(home, "new")));
                Recent.Update(project, "existing");
                Assert(!File.Exists(Path.Combine(home, "RecentProjects.json")));
                Blocked(() => Settings.RememberUpdates(true, Settings.Version()));
                Blocked(() => saved.Save(Settings.Version()));
                return;
            }
            saved.diskReserveGB = Int32.Parse(args[1]);
            saved.Save(Settings.Version());
            Assert(Settings.Load().diskReserveGB == saved.diskReserveGB);
            if (saved.diskReserveGB == 0)
            {
                Settings.RememberUpdates(true, Settings.Version());
                Assert(Settings.Load().diskReserveGB == 0);
                new Request { Create = true, Project = Path.Combine(home, "new", "new.s3proj") }.Validate();
            }
        }
    }
}
