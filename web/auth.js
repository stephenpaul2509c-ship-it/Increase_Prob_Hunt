// Same-origin API requests carry the session's CSRF token; credentials stay in HttpOnly cookies.
(() => {
  const originalFetch = window.fetch.bind(window);
  const session = originalFetch('/api/session').then(async response => {
    if (!response.ok || response.redirected) {
      location.assign('/login?next=' + encodeURIComponent(location.pathname + location.search));
      throw new Error('Login required');
    }
    return response.json();
  });
  window.fetch = async (input, options = {}) => {
    const url = new URL(input instanceof Request ? input.url : input, location.href);
    if (url.origin !== location.origin) return originalFetch(input, options);
    const method = (options.method || (input instanceof Request ? input.method : 'GET')).toUpperCase();
    if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) {
      const headers = new Headers(options.headers || (input instanceof Request ? input.headers : undefined));
      headers.set('X-CSRF-Token', (await session).csrf);
      options = {...options, headers};
    }
    const response = await originalFetch(input, options);
    if (response.status === 401 || (response.redirected && new URL(response.url).pathname === '/login')) {
      location.assign('/login?next=' + encodeURIComponent(location.pathname + location.search));
      throw new Error('Session expired');
    }
    return response;
  };
  document.addEventListener('DOMContentLoaded', async () => {
    try {
      const owner = await session;
      document.querySelectorAll('form[method="POST"], form[method="post"]').forEach(form => {
        if (new URL(form.action, location.href).origin !== location.origin) return;
        const token = document.createElement('input');
        token.type = 'hidden'; token.name = 'csrf'; token.value = owner.csrf;
        form.appendChild(token);
      });
      const button = document.createElement('button');
      button.textContent = 'Sign out';
      button.style.cssText = 'position:fixed;bottom:12px;left:12px;z-index:9999;background:#334155;color:white;padding:8px 14px;border-radius:8px;font:14px system-ui';
      button.onclick = async () => {
        await window.fetch('/logout', {method:'POST'});
        location.assign('/login');
      };
      document.body.appendChild(button);
    } catch (error) { console.warn('Authentication required'); }
  });
})();
