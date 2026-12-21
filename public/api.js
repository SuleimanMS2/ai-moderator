// Общий помощник для запросов к API (панель и админка)
const clientId = localStorage.clientId || (localStorage.clientId = crypto.randomUUID());

async function api(path, { method = 'GET', body, headers = {} } = {}) {
  const res = await fetch(path, {
    method,
    headers: { 'Content-Type': 'application/json', 'X-Client-Id': clientId, ...headers },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch (e) { /* не JSON */ }
    const err = new Error(typeof detail === 'string' ? detail : 'Ошибка запроса');
    err.status = res.status;
    throw err;
  }
  return res.status === 204 ? null : res.json();
}
