namespace DevToolsHub;

/// <summary>Site-wide switches for which pages visitors can see.</summary>
public static class SiteFeatures
{
    /// <summary>
    /// When true the site shows only the AI Agent Builder: navigation is hidden and every other page
    /// redirects to it. Set to false to bring all tools back (tools/verify-seo.sh reads this line).
    /// </summary>
    public static bool AgentBuilderOnly { get; } = false;

    public const string AgentBuilderHref = "ai-agent-builder";

    /// <summary>Routes that stay reachable in agent-only mode (e.g. printed dynamic QR codes must keep working).</summary>
    private static readonly string[] AlwaysVisiblePrefixes = ["q/"];

    /// <param name="relativePath">Base-relative path without query string, e.g. "json-formatter".</param>
    public static bool IsVisible(string relativePath)
    {
        if (!AgentBuilderOnly) return true;
        var path = relativePath.Trim('/');
        return path.Equals(AgentBuilderHref, StringComparison.OrdinalIgnoreCase)
            || AlwaysVisiblePrefixes.Any(p => path.StartsWith(p, StringComparison.OrdinalIgnoreCase));
    }
}
