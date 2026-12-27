// Where the simulator API runs.
// Hosted (the Hugging Face Space, or any host that serves this site and the API
// from one origin): the API is under /api on the same origin.
// Local development: this folder is served by serve_site.mjs on port 8080 and the
// API runs separately on port 8000.
const page = globalThis.location;
const LOCAL_DEV = Boolean(page) && page.port === "8080";

export const API_BASE = LOCAL_DEV ? "http://127.0.0.1:8000" : "/api";
