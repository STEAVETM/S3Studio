// Compile as a standalone console program. Pass the staged application directory.
using System;
using System.IO;
using System.Reflection;

class TestDownloadProgress
{
    public static void Main(string[] args)
    {
        var app=Assembly.LoadFrom(Path.Combine(args[0], "S3Studio2.exe"));
        var type=app.GetType("S3Studio.Bootstrap+Progress",true);
        var model=Activator.CreateInstance(type, Path.Combine(args[0],"bootstrap","downloads.json"));
        Action<string> send = line => type.GetMethod("Update").Invoke(model, new object[]{line});
        Func<string,string> value = name => type.GetField(name).GetValue(model).ToString();
        send("@component\tpython-3.12.10-embed-amd64.zip\t下载中\t5566803");
        if (!value("Count").StartsWith("1 / ") || !value("Detail").Contains("50%") ||
            !value("Heading").Contains("Python") || value("Percent")=="100") throw new Exception("file progress");
        send("@component\tmaprow.onnx\t安装中\t213032");
        if (value("Percent")!="99") throw new Exception("completed before verification");
        send("运行环境已就绪。");
        if (value("Percent")!="100") throw new Exception("verification");
        Console.WriteLine("PASS bootstrap progress, component, percentage, final verification");
    }
}
