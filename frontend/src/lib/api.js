const STAFF_KEY_STORAGE = "fishFelloStaffKey";
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "";

export function getStaffKey() {
  return localStorage.getItem(STAFF_KEY_STORAGE) || "";
}

export function setStaffKey(key) {
  localStorage.setItem(STAFF_KEY_STORAGE, key);
}

async function request(path, { method = "GET", body, staff = false } = {}) {
  const headers = { "Content-Type": "application/json" };
  if (staff) headers["X-Staff-Key"] = getStaffKey();

  const res = await fetch(`${API_BASE_URL}${path}`, {
    method,
    headers,
    body: body ? JSON.stringify(body) : undefined,
  });

  if (!res.ok) {
    const detail = await res.json().catch(() => ({}));
    throw new Error(detail.detail || `Request failed (${res.status})`);
  }
  return res.json();
}

export function sendChatMessage(conversationId, message, toolRequests = [], conversationContext = []) {
  return request("/chat", {
    method: "POST",
    body: {
      conversation_id: conversationId,
      message,
      tool_requests: toolRequests,
      conversation_context: conversationContext,
    },
  });
}

export function fetchInventory() {
  return request("/inventory");
}

export function fetchPendingReviews() {
  return request("/staff/reviews", { staff: true });
}

export function fetchNotificationCount() {
  return request("/staff/notifications", { staff: true });
}

export function decideReview(conversationId, decision, staffNote = "") {
  return request(`/staff/review/${conversationId}`, {
    method: "POST",
    staff: true,
    body: { decision, staff_note: staffNote },
  });
}

export function updateStock(items) {
  return request("/staff/stock", {
    method: "POST",
    staff: true,
    body: { items },
  });
}


export function fetchStaffStockList() {
  return request("/staff/stock/list", { staff: true });
}



export async function uploadFishImages(fishId, fileList) {
  const formData = new FormData();
  for (const file of fileList) {
    formData.append("files", file);
  }

  const res = await fetch(`${API_BASE_URL}/staff/stock/${fishId}/images`, {
    method: "POST",
    headers: { "X-Staff-Key": getStaffKey() },
    body: formData,
  });

  if (!res.ok) {
    const detail = await res.json().catch(() => ({}));
    throw new Error(detail.detail || `Upload failed (${res.status})`);
  }
  return res.json();
}