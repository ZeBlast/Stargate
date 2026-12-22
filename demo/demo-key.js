// One key per request, shared by the recorder (Node) and the preview shim (browser):
// METHOD path[?sorted query][#JSON body with sorted keys]. Picture rotation (r) and
// cache-busting (_) are left out, so every variant of a picture finds the same file.
(function (root) {
  const DROP = new Set(['r', '_']);

  function sortDeep(v) {
    if (Array.isArray(v)) return v.map(sortDeep);
    if (v && typeof v === 'object') {
      const o = {};
      for (const k of Object.keys(v).sort()) o[k] = sortDeep(v[k]);
      return o;
    }
    return v;
  }

  function demoKey(method, url, body) {
    const u = new URL(url, 'http://x');
    const params = [...u.searchParams.entries()].filter(([k]) => !DROP.has(k));
    params.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0));
    let key = String(method || 'GET').toUpperCase() + ' ' + decodeURIComponent(u.pathname);
    if (params.length) key += '?' + params.map(([k, v]) => k + '=' + v).join('&');
    if (body != null && body !== '') {
      let parsed;
      try { parsed = JSON.parse(body); } catch { parsed = undefined; }
      if (parsed !== undefined) key += '#' + JSON.stringify(sortDeep(parsed));
    }
    return key;
  }

  if (typeof module === 'object' && module.exports) module.exports = { demoKey };
  else root.demoKey = demoKey;
})(typeof window !== 'undefined' ? window : globalThis);
