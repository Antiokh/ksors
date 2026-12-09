# Legacy URL redirects — sunarodnici.rs

**Generated 2026-12-09:** 927 unique historical paths, from verified Directus readback of 486 alias changes. Each anchored rule accepts the old path with or without a trailing slash; query parameters are preserved. Only public URL mappings are included. No credentials or database data.

## Why
Nuxt should remain the primary route resolver. Only after a genuine HTTP 404 from Nuxt should Nginx look up a legacy redirect. A current route must never be shadowed by an obsolete mapping. Unknown URLs must remain HTTP 404; do not redirect everything to the homepage.

```mermaid
flowchart TD
    A[Request] --> B[Existing Nuxt proxy]
    B --> C{HTTP 404?}
    C -->|No| D[Return upstream response]
    C -->|Yes| E[Named legacy fallback]
    E --> F{Exact legacy match?}
    F -->|Yes| G[302 to current URL]
    F -->|No| H[404]
    G --> B
```

## Install
1. Back up the existing server configuration and any legacy redirect include. Copy [legacy-redirects.conf](legacy-redirects.conf) to e.g. `/etc/nginx/sunarodnici-redirects.conf`. Start with temporary 302.
2. In the **existing Nuxt proxy location** (not API, Directus, assets or the server globally), add:
```nginx
proxy_intercept_errors on;
error_page 404 = @ksors_legacy;
```
3. In the same HTTPS server block add (or adapt the existing named fallback if one already exists):
```nginx
location @ksors_legacy {
    include /etc/nginx/sunarodnici-redirects.conf;
    return 404;
}
```
Keep the existing proxy_pass, upstream, headers, timeouts, TLS and other routes unchanged. Do not introduce a second conflicting location. The unmatched fallback above returns a genuine nginx 404 (not necessarily the original Nuxt error page). If the branded error body must be retained, adapt the existing error handler separately. `try_files` checks local files; it cannot detect a 404 from an upstream proxy, so use `proxy_intercept_errors` and `error_page`.

4. Run `sudo nginx -t && sudo systemctl reload nginx` (adapt reload command to your deployment).

## Check
```bash
curl -sS -o /dev/null -D - 'https://sunarodnici.rs/news/55?utm_source=test'
curl -sS -o /dev/null -D - 'https://sunarodnici.rs/2020/09/04/55/'
curl -sS -o /dev/null -D - 'https://sunarodnici.rs/news/944'
curl -sS -o /dev/null -D - 'https://sunarodnici.rs/news/2020-09-04-v-serbii-pochtili-pamyat-nikolaya-raevskogo'
curl -sS -o /dev/null -D - 'https://sunarodnici.rs/news/943'
curl -sS -o /dev/null -D - 'https://sunarodnici.rs/news/ksors-route-preview-nonexistent-000000'
```
Expected: first three 302 to the corresponding canonical URL (first preserves the query); fourth 200; fifth 404 (ambiguous former route, deliberately excluded); sixth 404. Verify all mapped sources and destinations, trailing slashes, query strings, no loops/chains, sitemap and unrelated routes. The old routes /news/924 and /news/943 are deliberately excluded because each was claimed by distinct articles; no redirect is generated for either. Both articles now have distinct canonical aliases.

After successful production checks replace the include with [legacy-redirects-301.conf](legacy-redirects-301.conf), validate and reload again. Verify permanent 301 redirects and target HTTP 200. Do not promote before checking: browsers and search engines may cache 301s. Roll back the include/config and reload if needed. Do not revert database aliases blindly.

## References
- https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_intercept_errors
- https://nginx.org/en/docs/http/ngx_http_core_module.html#error_page
- https://nginx.org/en/docs/http/ngx_http_rewrite_module.html#rewrite

Production deployment and full public HTTP verification remain outstanding. The 927 rules were checked against the verified final Directus export.
