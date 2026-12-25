// Dumps ONI game API signatures using MetadataLoadContext (no code is executed or loaded into the runtime,
// so default-interface-method assemblies and missing dependencies do not break it).
// Args: <ManagedDir> <OutDir> [@typelistfile | TypeName ...]
using System.Reflection;
using System.Text;

var managed = args[0];
var outDir = args[1];
var names = new List<string>();
foreach (var a in args.Skip(2))
{
    if (a.StartsWith("@")) names.AddRange(File.ReadAllLines(a.Substring(1)).Select(l => l.Trim()).Where(l => l != "" && !l.StartsWith("#")));
    else names.Add(a);
}
names = names.Select(n => n.Replace("\\", "")).Distinct().ToList();
Directory.CreateDirectory(outDir);

var paths = Directory.GetFiles(managed, "*.dll");
var resolver = new PathAssemblyResolver(paths);
using var mlc = new MetadataLoadContext(resolver, "mscorlib");
var all = new List<(Type T, string Asm)>();
foreach (var f in new[] { "Assembly-CSharp.dll", "Assembly-CSharp-firstpass.dll" })
{
    var asm = mlc.LoadFromAssemblyPath(Path.Combine(managed, f));
    Type[] types;
    try { types = asm.GetTypes(); }
    catch (ReflectionTypeLoadException ex)
    {
        types = ex.Types.Where(t => t != null).ToArray();
        Console.Error.WriteLine($"{f}: ReflectionTypeLoadException, {types.Length} loaded");
    }
    foreach (var t in types) all.Add((t, f));
}
var utf8 = new UTF8Encoding(false);
File.WriteAllLines(Path.Combine(outDir, "types.txt"),
    all.Select(x => (x.T.FullName ?? x.T.Name) + "\t[" + x.Asm + "]").OrderBy(s => s, StringComparer.Ordinal), utf8);

string Fmt(Type t)
{
    if (t == null) return "null";
    try
    {
        if (t.IsByRef) return Fmt(t.GetElementType()) + "&";
        if (t.IsPointer) return Fmt(t.GetElementType()) + "*";
        if (t.IsArray) return Fmt(t.GetElementType()) + "[" + new string(',', t.GetArrayRank() - 1) + "]";
        if (t.IsGenericType && !t.IsGenericTypeDefinition)
            return t.GetGenericTypeDefinition().FullName + "<" + string.Join(", ", t.GetGenericArguments().Select(Fmt)) + ">";
        if (t.IsGenericParameter) return t.Name;
        return t.FullName ?? t.Name;
    }
    catch (Exception e) { return "?" + t.Name + "(" + e.GetType().Name + ")"; }
}
string Vis(MethodBase m) => m.IsPublic ? "public" : m.IsPrivate ? "private" : m.IsFamily ? "protected" : m.IsAssembly ? "internal" : m.IsFamilyOrAssembly ? "protected internal" : "private protected";
string FVis(FieldInfo m) => m.IsPublic ? "public" : m.IsPrivate ? "private" : m.IsFamily ? "protected" : m.IsAssembly ? "internal" : m.IsFamilyOrAssembly ? "protected internal" : "private protected";
string Ps(MethodBase m)
{
    try
    {
        return "(" + string.Join(", ", m.GetParameters().Select(p =>
        {
            var s = p.IsOut ? "out " : p.ParameterType.IsByRef ? "ref " : "";
            s += Fmt(p.ParameterType) + " " + p.Name;
            if (p.HasDefaultValue)
            {
                var d = p.RawDefaultValue;
                s += d == null ? " = null" : d is string ds ? " = \"" + ds + "\"" : " = " + d;
            }
            return s;
        })) + ")";
    }
    catch (Exception e) { return "(?" + e.GetType().Name + ")"; }
}
string Meth(MethodBase m)
{
    var mods = Vis(m) + (m.IsStatic ? " static" : "") + (m.IsAbstract ? " abstract" : (m.IsVirtual && !m.IsFinal ? " virtual" : ""));
    if (m is ConstructorInfo) return mods + " ctor " + Ps(m);
    var mi = (MethodInfo)m;
    var g = m.IsGenericMethod ? "<" + string.Join(", ", m.GetGenericArguments().Select(x => x.Name)) + ">" : "";
    return mods + " " + Fmt(mi.ReturnType) + " " + m.Name + g + Ps(m);
}
const BindingFlags Decl = BindingFlags.Instance | BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.DeclaredOnly;
const BindingFlags AllF = BindingFlags.Instance | BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic;

void Members(Type t, bool declared, List<string> o)
{
    var fl = declared ? Decl : AllF;
    bool Keep(MemberInfo m) => declared || m.DeclaringType != t;
    string From(MemberInfo m) => declared ? "" : "   // from " + m.DeclaringType.FullName;
    o.Add("-- fields");
    foreach (var f in t.GetFields(fl).Where(Keep).OrderBy(x => x.Name, StringComparer.Ordinal))
    {
        var mods = FVis(f) + (f.IsStatic ? " static" : "") + (f.IsLiteral ? " const" : f.IsInitOnly ? " readonly" : "");
        var line = mods + " " + Fmt(f.FieldType) + " " + f.Name;
        if (f.IsLiteral) { try { line += " = " + f.GetRawConstantValue(); } catch { } }
        o.Add(line + From(f));
    }
    o.Add("-- properties");
    foreach (var p in t.GetProperties(fl).Where(Keep).OrderBy(x => x.Name, StringComparer.Ordinal))
    {
        var g = p.GetMethod; var s = p.SetMethod; var r = g ?? s;
        var acc = new List<string>();
        if (g != null) acc.Add("get(" + Vis(g) + ")");
        if (s != null) acc.Add("set(" + Vis(s) + ")");
        var ip = p.GetIndexParameters();
        var idx = ip.Length > 0 ? "[" + string.Join(", ", ip.Select(x => Fmt(x.ParameterType) + " " + x.Name)) + "]" : "";
        o.Add(Vis(r) + (r.IsStatic ? " static" : "") + " " + Fmt(p.PropertyType) + " " + p.Name + idx + " { " + string.Join(" ", acc) + " }" + From(p));
    }
    o.Add("-- constructors");
    if (declared) foreach (var c in t.GetConstructors(Decl)) o.Add(Meth(c));
    o.Add("-- methods");
    foreach (var m in t.GetMethods(fl).Where(x => Keep(x) && !x.IsSpecialName).OrderBy(x => x.Name, StringComparer.Ordinal))
        o.Add(Meth(m) + From(m));
    o.Add("-- events");
    foreach (var e in t.GetEvents(fl).Where(Keep).OrderBy(x => x.Name, StringComparer.Ordinal))
        o.Add("event " + Fmt(e.EventHandlerType) + " " + e.Name + From(e));
}

var resolve = new List<string>();
foreach (var name in names)
{
    var c = all.Where(x => x.T.FullName == name).ToList();
    var how = "exact";
    if (c.Count == 0) { c = all.Where(x => x.T.FullName != null && (x.T.FullName.EndsWith("." + name) || x.T.FullName.EndsWith("+" + name))).ToList(); how = "suffix"; }
    if (c.Count == 0)
    {
        var shortName = name.Split('.', '+').Last();
        var near = all.Where(x => x.T.Name.Contains(shortName, StringComparison.OrdinalIgnoreCase)).Select(x => x.T.FullName).Take(15);
        resolve.Add("NOTFOUND\t" + name + "\tnearest: " + string.Join(" | ", near));
        continue;
    }
    if (c.Count > 1) resolve.Add("AMBIGUOUS\t" + name + "\t" + string.Join(" | ", c.Select(x => x.T.FullName)));
    foreach (var (t, asm) in c)
    {
        resolve.Add($"OK({how})\t{name}\t{t.FullName}\t[{asm}]");
        var o = new List<string>();
        var kind = t.IsEnum ? "enum" : t.IsInterface ? "interface" : t.IsValueType ? "struct" : (t.IsAbstract && t.IsSealed) ? "static class" : t.IsAbstract ? "abstract class" : t.IsSealed ? "sealed class" : "class";
        o.Add($"# {t.FullName}  [{asm}]");
        o.Add($"kind: {kind}; visibility: " + ((t.IsPublic || t.IsNestedPublic) ? "public" : "non-public"));
        var chain = new List<string>();
        try { for (var b = t.BaseType; b != null; b = b.BaseType) chain.Add(Fmt(b)); } catch (Exception e) { chain.Add("?" + e.GetType().Name); }
        o.Add("base chain: " + string.Join(" -> ", chain));
        try { o.Add("interfaces: " + string.Join(", ", t.GetInterfaces().Select(Fmt))); } catch (Exception e) { o.Add("interfaces: ?" + e.GetType().Name); }
        if (t.IsGenericTypeDefinition) o.Add("generic parameters: " + string.Join(", ", t.GetGenericArguments().Select(x => x.Name)));
        o.Add("declared nested types: " + string.Join(", ", t.GetNestedTypes(BindingFlags.Public | BindingFlags.NonPublic).Select(x => x.FullName)));
        if (t.IsEnum)
        {
            o.Add("-- enum members");
            foreach (var f in t.GetFields(BindingFlags.Static | BindingFlags.Public))
                o.Add(f.Name + " = " + f.GetRawConstantValue());
            o.Add("");
        }
        o.Add("");
        o.Add("===== DECLARED members =====");
        Members(t, true, o);
        o.Add("");
        o.Add("===== INHERITED members (from base types; private members of bases not reliable) =====");
        Members(t, false, o);
        var fn = new string(t.FullName.Select(ch => "\\/:*?\"<>|".Contains(ch) ? '_' : ch).ToArray()) + ".txt";
        File.WriteAllLines(Path.Combine(outDir, fn), o, utf8);
    }
}
File.WriteAllLines(Path.Combine(outDir, "resolve.txt"), resolve, utf8);
Console.WriteLine($"types total: {all.Count}; targets: {names.Count}");
