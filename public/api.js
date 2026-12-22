// Общий помощник для запросов к API (панель и админка)
const clientId = localStorage.clientId || (localStorage.clientId = crypto.randomUUID());

// Ключ доступа к закрытым эфирам Zoom. Приходит при подключении или из секретной ссылки /#zoom=КЛЮЧ.
// Часть адреса после # браузер на сервер не отправляет, поэтому ключ не попадает в логи.
const zoomLink = location.hash.match(/^#zoom=([\w-]+)$/);
if (zoomLink) {
  localStorage.zoomKey = zoomLink[1];
  history.replaceState(null, '', location.pathname);
}

async function api(path, { method = 'GET', body, headers = {} } = {}) {
  const res = await fetch(path, {
    method,
    headers: {
      'Content-Type': 'application/json',
      'X-Client-Id': clientId,
      ...(localStorage.zoomKey ? { 'X-Zoom-Key': localStorage.zoomKey } : {}),
      ...headers,
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail;
      // Ошибка проверки полей (Pydantic): показываем текст первой ошибки
      if (Array.isArray(detail)) detail = detail[0].msg.replace('Value error, ', ''); } catch (e) { /* не JSON */ }
    const err = new Error(typeof detail === 'string' ? detail : 'Ошибка запроса');
    err.status = res.status;
    throw err;
  }
  return res.status === 204 ? null : res.json();
}
