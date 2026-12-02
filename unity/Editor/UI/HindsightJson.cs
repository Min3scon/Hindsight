using System;
using UnityEngine;

namespace Hindsight.Editor
{
    /// <summary>JsonUtility for JSON read from files and journals (#182): JsonUtility recurses natively on nesting and
    /// overflows the stack on a few thousand brackets, so deeper JSON is refused first as JsonUtility refuses bad JSON.</summary>
    internal static class HindsightJson
    {
        /// <summary>Hindsight's own JSON nests 4 deep at most.</summary>
        public const int MostDepth = 64;

        public static T FromJson<T>(string json)
        {
            int depth = 0;
            bool quoted = false;
            for (int i = 0; i < (json?.Length ?? 0); i++)
            {
                char c = json[i];
                if (quoted) { if (c == '\\') i++; else if (c == '"') quoted = false; }
                else if (c == '"') quoted = true;
                else if ((c == '[' || c == '{') && ++depth > MostDepth) throw new ArgumentException("JSON nested more than " + MostDepth + " deep");
                else if (c == ']' || c == '}') depth--;
            }
            return JsonUtility.FromJson<T>(json);
        }
    }
}
