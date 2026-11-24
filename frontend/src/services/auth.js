import { BACKEND_URL } from '../config/backend';
import axios from 'axios';

const API_BASE_URL = `${BACKEND_URL}`;

axios.defaults.withCredentials = true;

export async function loginUser(email, password) {
  try {
    const res = await axios.post(`${API_BASE_URL}/api/auth/login`, { email, password }, { timeout: 10000 });
    if (res.data.access_token) {
      localStorage.setItem('aiforge_jwt', res.data.access_token);
      axios.defaults.headers.common['Authorization'] = `Bearer ${res.data.access_token}`;
    }
    return res.data;
  } catch (err) {
    const msg = err.response?.data?.detail || 'Invalid email or password.';
    throw new Error(msg);
  }
}

export async function registerUser(name, email, password) {
  try {
    const res = await axios.post(`${API_BASE_URL}/api/auth/register`, { name, email, password }, { timeout: 10000 });
    if (res.data.access_token) {
      localStorage.setItem('aiforge_jwt', res.data.access_token);
      axios.defaults.headers.common['Authorization'] = `Bearer ${res.data.access_token}`;
    }
    return res.data;
  } catch (err) {
    const msg = err.response?.data?.detail || 'Registration failed. Email may already be registered.';
    throw new Error(msg);
  }
}

export async function logoutUser() {
  try {
    await axios.post(`${API_BASE_URL}/api/auth/logout`, {}, { timeout: 5000 });
  } catch (err) {
    console.warn('Logout request failed:', err);
  } finally {
    localStorage.removeItem('aiforge_jwt');
    delete axios.defaults.headers.common['Authorization'];
  }
}

export async function fetchCurrentUser() {
  const token = localStorage.getItem('aiforge_jwt');
  if (token) {
    axios.defaults.headers.common['Authorization'] = `Bearer ${token}`;
  }

  try {
    const res = await axios.get(`${API_BASE_URL}/api/auth/me`, { timeout: 8000 });
    return res.data;
  } catch (err) {
    // Backend unreachable (starting, restarting or stopped) while a token exists: that says nothing about the
    // session, so the caller waits and retries instead of showing the sign-in page.
    if (!err?.response && localStorage.getItem('aiforge_jwt')) {
      throw err;
    }
    if (err?.response?.status === 401) {
      // The shared 401 handler (auth/authFetch.js) already cleared the token if this request carried it. A token
      // that is still there was stored while the request was in flight (a sign-in): ask again with it.
      if (localStorage.getItem('aiforge_jwt') && err.config?.headers?.Authorization !== `Bearer ${localStorage.getItem('aiforge_jwt')}`) {
        return fetchCurrentUser();
      }
      delete axios.defaults.headers.common['Authorization'];
      return null;   // not signed in: protected pages ask for a sign-in
    }
    console.warn('Fetch current user failed:', err);
    return null;
  }
}

export async function passwordResetHelp(email) {
  const res = await axios.post(`${API_BASE_URL}/api/auth/forgot-password`, { email }, { timeout: 10000 });
  return res.data.message;
}

const failure = (err, text) => new Error(typeof err.response?.data?.detail === 'string' ? err.response.data.detail : text);

export async function updateProfile(name) {
  try {
    return (await axios.put(`${API_BASE_URL}/api/auth/me`, { name }, { timeout: 10000 })).data;
  } catch (err) {
    throw failure(err, 'Your name could not be saved.');
  }
}

export async function changePassword(currentPassword, newPassword) {
  try {
    await axios.post(`${API_BASE_URL}/api/auth/change-password`, { current_password: currentPassword, new_password: newPassword }, { timeout: 15000 });
  } catch (err) {
    throw failure(err, 'Your password could not be changed.');
  }
}
