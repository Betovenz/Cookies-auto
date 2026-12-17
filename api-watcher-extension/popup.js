const STORAGE_KEY = "apiRequests";
const ACCOUNT_STORAGE_KEY = "detectedAccount";
const listElement = document.querySelector("#request-list");
const emptyElement = document.querySelector("#empty");
const totalElement = document.querySelector("#total");
const accountNameElement = document.querySelector("#account-name");

function formatTime(timestamp) {
  return new Intl.DateTimeFormat("th-TH", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit"
  }).format(new Date(timestamp));
}

function makeRequestCard(request) {
  const card = document.createElement("article");
  card.className = "request";

  const top = document.createElement("div");
  top.className = "request-top";

  const method = document.createElement("span");
  method.className = "method";
  method.textContent = request.method;

  const meta = document.createElement("span");
  meta.className = "meta";
  meta.textContent = `${request.type} • ${request.count} ครั้ง • ${formatTime(request.lastSeen)}`;

  const endpoint = document.createElement("code");
  endpoint.className = "endpoint";
  endpoint.textContent = request.endpoint;

  top.append(method, meta);
  card.append(top, endpoint);
  return card;
}

async function render() {
  const result = await chrome.storage.local.get({
    [STORAGE_KEY]: [],
    [ACCOUNT_STORAGE_KEY]: null
  });
  const requests = result[STORAGE_KEY];
  listElement.replaceChildren(...requests.map(makeRequestCard));
  totalElement.textContent = String(requests.length);
  emptyElement.hidden = requests.length > 0;
  accountNameElement.textContent =
    result[ACCOUNT_STORAGE_KEY]?.name ?? "ยังไม่พบ — รีเฟรชหน้า Creator";
}

document.querySelector("#refresh").addEventListener("click", render);
document.querySelector("#clear").addEventListener("click", async () => {
  await chrome.storage.local.set({ [STORAGE_KEY]: [] });
  await render();
});

chrome.storage.onChanged.addListener((changes, areaName) => {
  if (
    areaName === "local" &&
    (changes[STORAGE_KEY] || changes[ACCOUNT_STORAGE_KEY])
  ) {
    render();
  }
});

render();
