import { BACKEND_URL } from '../config/backend';
/**
 * AIForge Universal Command Center Service
 * ========================================
 * Intent detection, smart context routing, and local command history management.
 */

import axios from "axios";

const API_BASE = import.meta.env.VITE_API_URL || `${BACKEND_URL}`;
const RECENT_COMMANDS_KEY = "aiforge_recent_command_history";

export function getRecentCommands() {
  try {
    const raw = localStorage.getItem(RECENT_COMMANDS_KEY);
    if (!raw) {
      const defaults = [
        "Debug this Python code",
        "Continue my current project",
        "Create a study plan for DBMS",
        "Research event streaming Kafka vs Redpanda"
      ];
      localStorage.setItem(RECENT_COMMANDS_KEY, JSON.stringify(defaults));
      return defaults;
    }
    return JSON.parse(raw);
  } catch (err) {
    return [];
  }
}

export function addRecentCommand(query) {
  if (!query || !query.trim()) return;
  try {
    const current = getRecentCommands();
    const filtered = current.filter(q => q.toLowerCase() !== query.trim().toLowerCase());
    const updated = [query.trim(), ...filtered].slice(0, 10);
    localStorage.setItem(RECENT_COMMANDS_KEY, JSON.stringify(updated));
  } catch (err) {
    console.error("Error saving recent command:", err);
  }
}

export function clearRecentCommands() {
  try {
    localStorage.removeItem(RECENT_COMMANDS_KEY);
  } catch (err) {
    console.error("Error clearing command history:", err);
  }
}

export async function resolveCommandIntent({ query, currentProjectId, currentView }) {
  const res = await axios.post(`${API_BASE}/api/command/route`, {
    query, current_project_id: currentProjectId, current_view: currentView
  }, { timeout: 6000 });
  return res.data.resolution;
}

export async function quickRememberNote(content) {
  return (await axios.post(`${API_BASE}/api/command/quick-remember`, { content }, { timeout: 6000 })).data;
}
