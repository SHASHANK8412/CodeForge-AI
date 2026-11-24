/** AI Memory API. A failed request throws: nothing is kept in the browser and presented as saved. */
import { BACKEND_URL } from '../config/backend';
import axios from 'axios';

const API_BASE = import.meta.env.VITE_API_URL || `${BACKEND_URL}`;

const base = `${API_BASE}/api/memory`;
const opts = { timeout: 10000 };

// Earlier versions kept a copy of memories in the browser, shared by everyone who signed in on it.
try { localStorage.removeItem('aiforge_ai_memory_items'); } catch { /* storage unavailable */ }

// Only real changes notify listeners: the memory page reloads on this event.
const changed = (value) => {
  window.dispatchEvent(new CustomEvent('aiforge:memory-updated'));
  return value;
};

export async function fetchMemories({ scope, projectId, category, search, sortBy = 'recent' } = {}) {
  return (await axios.get(`${base}/list`, { ...opts, params: { scope, project_id: projectId, category, search, sort_by: sortBy } })).data.memories;
}

export async function createMemory(payload) {
  return changed((await axios.post(base, payload, opts)).data.memory);
}

export async function updateMemory(memoryId, payload) {
  return changed((await axios.put(`${base}/${memoryId}`, payload, opts)).data.memory);
}

export async function deleteMemory(memoryId) {
  return changed((await axios.delete(`${base}/${memoryId}`, opts)).data.success);
}

export async function clearProjectMemory(projectId) {
  return changed((await axios.delete(`${base}/project/${projectId}`, opts)).data.deleted_count);
}

export async function clearAllMemory() {
  return changed((await axios.delete(`${base}/clear/all`, opts)).data.deleted_count);
}
