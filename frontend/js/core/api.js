/* Talks to the server. Every failure becomes an ApiError with a message fit to show. */

export class ApiError extends Error {
  constructor(message, status = 0) {
    super(message);
    this.status = status;
  }
}

/** {a: 1, b: ["x", "y"], c: ""} becomes ?a=1&b=x&b=y */
export function query(values = {}) {
  const search = new URLSearchParams();
  for (const [name, value] of Object.entries(values)) {
    if (Array.isArray(value)) value.forEach((item) => search.append(name, item));
    else if (value !== undefined && value !== null && value !== "") search.append(name, value);
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

async function call(method, path, { params, body, signal } = {}) {
  const options = { method, signal, headers: { Accept: "application/json" } };
  if (body instanceof FormData) options.body = body;
  else if (body !== undefined) {
    options.body = JSON.stringify(body);
    options.headers["Content-Type"] = "application/json";
  }
  let response;
  try {
    response = await fetch(`/api/${path}${query(params)}`, options);
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new ApiError("The server did not answer. Check that the server window is still open, then try again.");
  }
  const reply = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(reply?.error ?? `The server answered with error ${response.status}.`, response.status);
  return reply;
}

export const get = (path, params, signal) => call("GET", path, { params, signal });
export const post = (path, body = {}) => call("POST", path, { body });
export const patch = (path, body) => call("PATCH", path, { body });
export const remove = (path) => call("DELETE", path);

export function download(path) {
  const link = document.createElement("a");
  link.href = `/api/${path}`;
  link.download = "";
  document.body.append(link);
  link.click();
  link.remove();
}
