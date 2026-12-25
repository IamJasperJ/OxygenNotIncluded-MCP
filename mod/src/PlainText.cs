using System.Collections.Generic;
using System.Text.RegularExpressions;
using Newtonsoft.Json.Linq;

namespace OniAiBridge
{
    public static class PlainText
    {
        private static readonly Regex Tags = new Regex("<[^>]*>", RegexOptions.Compiled);

        private static readonly Regex Bullet = new Regex(@"^(?:[•*\-]\s*)+", RegexOptions.Compiled);

        private static readonly Regex Whitespace = new Regex(@"\s+", RegexOptions.Compiled);

        private static readonly Regex Newlines = new Regex(
            @"\r\n|[\r\n\v\f\u001c-\u001e\u0085\u2028\u2029]", RegexOptions.Compiled);

        private static readonly HashSet<string> HumanFields = new HashSet<string>
        {
            "name", "colony_name", "text", "message", "description", "detail"
        };

        public static string Strip(string value)
        {
            if (string.IsNullOrEmpty(value))
            {
                return "";
            }
            var lines = new List<string>();
            foreach (string raw in Newlines.Split(Tags.Replace(value, "")))
            {
                string line = Whitespace.Replace(Bullet.Replace(raw.Trim(), ""), " ").Trim();
                if (line.Length > 0)
                {
                    lines.Add(line);
                }
            }
            return string.Join("；", lines);
        }

        public static void CleanMessage(JToken token)
        {
            var obj = token as JObject;
            if (obj != null)
            {
                foreach (var property in obj.Properties())
                {
                    if (HumanFields.Contains(property.Name) && property.Value.Type == JTokenType.String)
                    {
                        property.Value = Strip((string)property.Value);
                    }
                    else if (property.Name == "legend" && property.Value is JObject)
                    {
                        foreach (var entry in ((JObject)property.Value).Properties())
                        {
                            if (entry.Value.Type == JTokenType.String)
                            {
                                entry.Value = Strip((string)entry.Value);
                            }
                        }
                    }
                    else if (property.Name == "status" && property.Value is JArray)
                    {
                        var items = (JArray)property.Value;
                        for (int i = 0; i < items.Count; i++)
                        {
                            if (items[i].Type == JTokenType.String)
                            {
                                items[i] = Strip((string)items[i]);
                            }
                        }
                    }
                    else
                    {
                        CleanMessage(property.Value);
                    }
                }
            }
            else if (token is JArray)
            {
                foreach (var child in (JArray)token)
                {
                    CleanMessage(child);
                }
            }
        }
    }
}
