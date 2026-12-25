namespace OniAiBridge.GameApi
{
    internal static class GameText
    {
        public static string Clean(string value)
        {
            if (string.IsNullOrEmpty(value))
            {
                return "";
            }
            value = STRINGS.UI.StripLinkFormatting(value);
            value = STRINGS.UI.StripStyleFormatting(value);
            return PlainText.Strip(value);
        }
    }
}
