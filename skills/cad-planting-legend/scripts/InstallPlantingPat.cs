using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
using Microsoft.Win32;

internal static class InstallPlantingPat
{
    private const string RootPath = @"Software\Autodesk\AutoCAD";
    private static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
    private static readonly StringComparer IgnoreCase = StringComparer.OrdinalIgnoreCase;
    private static readonly HashSet<string> Options = new HashSet<string>(new[]
        { "--release", "--product", "--profile", "--destination", "--receipt" }, IgnoreCase);

    public sealed class Manifest
    {
        public string library_revision { get; set; }
        public Pattern[] patterns { get; set; }
    }

    public sealed class Pattern
    {
        public string file { get; set; }
        public string sha256 { get; set; }
    }

    private static int Main(string[] args)
    {
        bool interactive = args.Length == 0 && !Console.IsInputRedirected;
        Console.OutputEncoding = new UTF8Encoding(false);
        try
        {
            var options = ReadOptions(args);
            bool inspect = options.ContainsKey("--discover");
            var result = Configure(options, inspect);
            Console.WriteLine(Json.Serialize(result));
            if (interactive)
                Console.WriteLine("PAT support path configured. Restart an open AutoCAD session before using MA.");
            return 0;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine(ex.Message);
            return 1;
        }
        finally
        {
            if (interactive)
            {
                Console.WriteLine("Press Enter to close.");
                Console.ReadLine();
            }
        }
    }

    private static Dictionary<string,string> ReadOptions(string[] args)
    {
        var result = new Dictionary<string,string>(IgnoreCase);
        for (int i=0;i<args.Length;i++)
        {
            string name=args[i];
            if (IgnoreCase.Equals(name,"--discover"))
                result.Add(name,"true");
            else
            {
                Need(Options.Contains(name) && i+1<args.Length,"Unknown option or missing value: "+name);
                result.Add(name,args[++i]);
            }
        }
        Need(!result.ContainsKey("--product") || result.ContainsKey("--release"),
             "Specify --release when selecting an AutoCAD product key explicitly.");
        return result;
    }

    private static object Configure(Dictionary<string,string> options,bool inspect)
    {
        using (var root=Open(Registry.CurrentUser,RootPath,"Initialize AutoCAD for this Windows user first."))
        {
            string release=Select(options,"--release",root.GetValue("CurVer") as string);
            using(var version=Open(root,release,"The selected AutoCAD release has not been initialized."))
            {
                string product=Select(options,"--product",version.GetValue("CurVer") as string);
                using(var profiles=Open(version,product+@"\Profiles","No initialized user profiles for the selected AutoCAD product."))
                {
                    string profile=Select(options,"--profile",profiles.GetValue("") as string);
                    string profilePath=profiles.Name+@"\"+profile+@"\General";
                    using(var settings=profiles.OpenSubKey(profile+@"\General",!inspect))
                    {
                        Need(settings!=null,"The AutoCAD profile has not been initialized: "+profile);
                        string before=settings.GetValue("ACAD",null,RegistryValueOptions.DoNotExpandEnvironmentNames) as string;
                        Need(!String.IsNullOrWhiteSpace(before),"The profile has no readable support file search path: "+profile);
                        if(inspect)return new { release,product,profile,registry_key=profilePath,previous_support_path=before };
                        var kind=settings.GetValueKind("ACAD");
                        Need(kind==RegistryValueKind.String || kind==RegistryValueKind.ExpandString,"Unexpected registry value type.");
                        return Install(options,settings,kind,before,release,product,profile,profilePath);
                    }
                }
            }
        }
    }

    private static object Install(Dictionary<string,string> options,RegistryKey settings,RegistryValueKind kind,
                                  string before,string release,string product,string profile,string profilePath)
    {
        string package=AppDomain.CurrentDomain.BaseDirectory;
        var manifest=Json.Deserialize<Manifest>(File.ReadAllText(Path.Combine(package,"pat-manifest.json"),Encoding.UTF8));
        Need(manifest!=null && Regex.IsMatch(manifest.library_revision??"",@"\A[a-fA-F0-9]{64}\z") &&
             manifest.patterns!=null && manifest.patterns.Length>0,"Invalid PAT package manifest.");
        var packages=manifest.patterns.ToDictionary(p=>p.file,p=>p.sha256,IgnoreCase);
        foreach(var row in packages)
        {
            Need(row.Key==Path.GetFileName(row.Key) && row.Key.EndsWith(".pat",StringComparison.OrdinalIgnoreCase) &&
                 Regex.IsMatch(row.Value??"", @"\A[a-fA-F0-9]{64}\z"),"Invalid PAT manifest entry: "+row.Key);
            Verify(Path.Combine(package,"PAT",row.Key),row.Value);
        }

        string local=Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        string managed=Path.Combine(local,"CADAutomation","PlantingPatterns");
        string fallback=Path.Combine(managed,manifest.library_revision.Substring(0,16),"PAT");
        string destination=Path.GetFullPath(Select(options,"--destination",fallback));
        Need(destination.IndexOf(';')<0,"The PAT directory cannot contain a semicolon.");
        string receiptPath=Select(options,"--receipt",Path.Combine(managed,"receipts",
            DateTime.UtcNow.ToString("yyyyMMddTHHmmssfff",CultureInfo.InvariantCulture)+"-"+Guid.NewGuid().ToString("N").Substring(0,8)+".json"));

        var seen=before.Split(';').Select(NormalizePath).ToArray();
        int already=Array.FindIndex(seen,p=>IgnoreCase.Equals(p,NormalizePath(destination)));
        CheckConflicts(already<0?seen:seen.Take(already),packages);
        Directory.CreateDirectory(destination);
        foreach(var row in packages)
        {
            string target=Path.Combine(destination,row.Key);
            if(!File.Exists(target))File.Copy(Path.Combine(package,"PAT",row.Key),target,false);
            Verify(target,row.Value);
        }

        string after=already>=0?before:before.TrimEnd(';')+";"+destination;
        var info=new { release,product,profile,registry_key=profilePath,pat_directory=destination,
                       pattern_count=packages.Count,library_revision=manifest.library_revision,changed=after!=before,
                       previous_support_path=before,support_path_after=after,registry_value_kind=kind.ToString(),
                       receipt=Path.GetFullPath(receiptPath),applies_on_next_start=true };
        Directory.CreateDirectory(Path.GetDirectoryName(info.receipt));
        using (var receipt=new FileStream(info.receipt,FileMode.CreateNew,FileAccess.Write,FileShare.Read))
        using (var writer=new StreamWriter(receipt,new UTF8Encoding(false)))
            writer.Write(Json.Serialize(info));

        string current=settings.GetValue("ACAD",null,RegistryValueOptions.DoNotExpandEnvironmentNames) as string;
        Need(current==before,"The CAD settings changed while preparing the PAT package. Run the installer again.");
        if(after!=before)settings.SetValue("ACAD",after,kind);
        Need((string)settings.GetValue("ACAD",null,RegistryValueOptions.DoNotExpandEnvironmentNames)==after,
             "Could not verify the saved AutoCAD support path.");
        return new { release,product,profile,pat_directory=destination,pattern_count=packages.Count,
                     changed=after!=before,receipt=info.receipt,applies_on_next_start=true };
    }

    private static void CheckConflicts(IEnumerable<string> paths,Dictionary<string,string> packages)
    {
        var resolved=new HashSet<string>(IgnoreCase);
        foreach(string dir in paths.Distinct(IgnoreCase))
        {
            if(dir.Length==0 || !Directory.Exists(dir))continue;
            foreach(string p in Directory.EnumerateFiles(dir,"*.pat"))
            {
                string name=Path.GetFileName(p);
                string expected;
                if(!packages.TryGetValue(name,out expected) || !resolved.Add(name))continue;
                Need(IgnoreCase.Equals(Hash(p),expected),"A different PAT with the same name already takes priority: "+p);
            }
        }
    }

    private static RegistryKey Open(RegistryKey parent,string name,string error)
    {
        Need(!String.IsNullOrWhiteSpace(name),error);
        var key=parent.OpenSubKey(name);
        Need(key!=null,error);
        return key;
    }

    private static string Select(Dictionary<string,string> options,string key,string fallback)
    {
        string value;
        return options.TryGetValue(key,out value)?value:fallback;
    }

    private static string NormalizePath(string path)
    {
        path=path.Trim().Trim('"');
        if(path.Length==0)return path;
        path=Environment.ExpandEnvironmentVariables(path);
        return Path.GetFullPath(path).TrimEnd(Path.DirectorySeparatorChar,Path.AltDirectorySeparatorChar);
    }

    private static string Hash(string path)
    {
        using(var file=File.OpenRead(path))
        using(var sha=SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(file)).Replace("-","");
    }

    private static void Verify(string path,string expected)
    {
        Need(File.Exists(path) && IgnoreCase.Equals(Hash(path),expected),"PAT file missing or differs: "+path);
    }

    private static void Need(bool condition,string message)
    {
        if(!condition)throw new InvalidOperationException(message);
    }
}
