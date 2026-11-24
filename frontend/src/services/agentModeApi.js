/** Agent Mode API. A failed request throws: there is no offline copy standing in for the server. */
import { BACKEND_URL } from '../config/backend';
import axios from 'axios';

const API_BASE = import.meta.env.VITE_API_URL || `${BACKEND_URL}`;

const tasks = `${API_BASE}/api/agents/tasks`;
const notify = () => window.dispatchEvent(new CustomEvent('aiforge:agent-tasks-updated'));

/** The server's explanation of a failed request, or a plain one. */
export function apiError(err, fallback) {
  const detail = err?.response?.data?.detail;
  return typeof detail === 'string' ? detail : err?.response ? fallback : 'The AIForge backend did not answer.';
}

export async function fetchAgents() {
  return (await axios.get(`${API_BASE}/api/agents`, { timeout: 10000 })).data.agents;
}

export async function createCustomAgent(payload) {
  return (await axios.post(`${API_BASE}/api/agents`, payload, { timeout: 10000 })).data.agent;
}

export async function deleteCustomAgent(agentId) {
  await axios.delete(`${API_BASE}/api/agents/${agentId}`, { timeout: 10000 });
}

export async function fetchTasks({ status, projectId } = {}) {
  return (await axios.get(tasks, { params: { status, project_id: projectId }, timeout: 10000 })).data.tasks;
}

export async function fetchTask(taskId) {
  return (await axios.get(`${tasks}/${taskId}`, { timeout: 10000 })).data.task;
}

export async function launchTask({ agentId, goal, projectId, memoryEnabled = true }) {
  const res = await axios.post(`${tasks}/launch`, {
    agent_id: agentId, goal, project_id: projectId || null, memory_enabled: memoryEnabled,
  }, { timeout: 30000 });
  notify();
  return res.data.task;
}

const control = (verb) => async (taskId, body = {}) => (await axios.post(`${tasks}/${taskId}/${verb}`, body, { timeout: 10000 })).data;
export const pauseTask = async (id) => (await control('pause')(id)).task;
export const resumeTask = async (id) => (await control('resume')(id)).task;
export const stopTask = async (id) => (await control('stop')(id)).task;
export const approveTaskAction = async (id, approved = true) => (await control('approve')(id, { approved })).task;
export const saveTaskToMemory = async (id) => control('save-memory')(id);
