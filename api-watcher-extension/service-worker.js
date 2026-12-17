const STORAGE_KEY = "apiRequests";
const MAX_ENDPOINTS = 500;
let writeQueue = Promise.resolve();

function sanitizeEndpoint(rawUrl) {
  try {
    const url = new URL(rawUrl);
    // Intentionally omit query strings, fragments, headers, bodies, and cookies.
    return `${url.origin}${url.pathname}`;
  } catch (_error) {
    return null;
  }
}

async function recordRequest(details) {
  if (details.initiator !== "https://creator.shopee.co.th") return;

  const endpoint = sanitizeEndpoint(details.url);
  if (!endpoint) return;

  const result = await chrome.storage.local.get({ [STORAGE_KEY]: [] });
  const requests = result[STORAGE_KEY];
  const key = `${details.method} ${endpoint}`;
  const existing = requests.find((item) => item.key === key);

  if (existing) {
    existing.count += 1;
    existing.lastSeen = Date.now();
    existing.type = details.type;
  } else {
    requests.push({
      key,
      method: details.method,
      endpoint,
      type: details.type,
      count: 1,
      lastSeen: Date.now()
    });
  }

  requests.sort((left, right) => right.lastSeen - left.lastSeen);
  await chrome.storage.local.set({
    [STORAGE_KEY]: requests.slice(0, MAX_ENDPOINTS)
  });
}

chrome.webRequest.onBeforeRequest.addListener(
  (details) => {
    writeQueue = writeQueue
      .then(() => recordRequest(details))
      .catch((error) => console.error("API Watcher storage error", error));
  },
  {
    urls: ["https://*.shopee.co.th/*"],
    types: ["xmlhttprequest"]
  }
);
