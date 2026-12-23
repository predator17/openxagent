/**
 * Validate an external URL before rendering it into an `<a href>` or navigating to it.
 *
 * Strictly parses with `new URL()` and allows ONLY `https:` or `http:` schemes,
 * blocking `javascript:`, `data:`, `vbscript:`, `file:`, and malformed URLs.
 */
export function safeExternalUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  const trimmed = url.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === 'https:' || parsed.protocol === 'http:') {
      return parsed.href;
    }
    return null;
  } catch {
    return null;
  }
}
