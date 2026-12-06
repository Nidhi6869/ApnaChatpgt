const BASE_URL = "http://127.0.0.1:8000/api";

// ---------------- TOKEN HELPERS ----------------
const getToken = () => localStorage.getItem("token");

const authHeaders = (extra = {}) => {
  const token = getToken();
  if (!token) throw new Error("Please login first");

  return {
    Authorization: `Bearer ${token}`,
    ...extra,
  };
};

// ---------------- SAFE RESPONSE HANDLER ----------------
const handleResponse = async (res) => {
  // Token expire ya galat: logout karke login page par bhejo
  if (res.status === 401) {
    localStorage.removeItem("token");
    window.location.href = "/login";
    throw new Error("Session expired. Please login again.");
  }

  const contentType = res.headers.get("content-type");

  if (!res.ok) {
    let errorMessage = "Something went wrong";

    if (contentType && contentType.includes("application/json")) {
      const errorData = await res.json().catch(() => ({}));
      errorMessage = errorData.detail || errorData.message || errorMessage;
    }

    throw new Error(errorMessage);
  }

  if (res.status === 204) return null;

  if (contentType && contentType.includes("application/json")) {
    return res.json();
  }

  return null;
};

// ---------------- CHAT ----------------
export const sendMessage = async (threadId, message) => {
  if (!threadId || !message) {
    throw new Error("threadId and message are required");
  }

  const res = await fetch(`${BASE_URL}/chat`, {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ threadId, message }),
  });

  return handleResponse(res);
};

// ---------------- VOICE ----------------
export const sendVoice = async (audioBlob) => {
  if (!audioBlob) {
    throw new Error("audioBlob is required");
  }

  const formData = new FormData();
  formData.append("file", audioBlob, "voice.webm");

  // Yahan Content-Type mat lagana, browser FormData ke liye khud lagata hai
  const res = await fetch(`${BASE_URL}/voice`, {
    method: "POST",
    headers: authHeaders(),
    body: formData,
  });

  return handleResponse(res);
};

// ---------------- THREADS ----------------
export const getThreads = async () => {
  const res = await fetch(`${BASE_URL}/thread`, {
    headers: authHeaders(),
  });
  return handleResponse(res);
};

export const getThreadMessages = async (threadId) => {
  if (!threadId) throw new Error("threadId is required");

  const res = await fetch(`${BASE_URL}/thread/${threadId}`, {
    headers: authHeaders(),
  });
  return handleResponse(res);
};

// ---------------- DELETE THREAD ----------------
export const deleteThread = async (threadId) => {
  if (!threadId) throw new Error("threadId is required");

  const res = await fetch(`${BASE_URL}/thread/${threadId}`, {
    method: "DELETE",
    headers: authHeaders(),
  });

  return handleResponse(res);
};

// -------------stream----------------
export const sendMessageStream = async (threadId, message, onChunk) => {
  if (!threadId || !message) {
    throw new Error("threadId and message are required");
  }

  const res = await fetch(`${BASE_URL}/chat/stream`, {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ threadId, message }),
  });

  if (!res.ok) await handleResponse(res);   // 401/400/500 yahin sambhal lega

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let full = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    full += decoder.decode(value, { stream: true });

    if (full.includes("[[ERROR]]")) {
      throw new Error("AI response failed");
    }
    onChunk(full);
  }

  return full;
};