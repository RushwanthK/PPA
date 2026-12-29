// Client for the insights service (insights_service/, FastAPI), which shows what the AI
// assistant did with the signed-in user's own questions. Same login token as the other two
// services. When REACT_APP_INSIGHTS_API_URL is not set (production for now), the page and
// its menu entry do not exist.
import axios from 'axios';
import { notifySessionExpired } from './authEvents';

const baseUrl = () => (process.env.REACT_APP_INSIGHTS_API_URL || '').replace(/\/+$/, '');

export const isInsightsConfigured = () => Boolean(baseUrl());

// Render's free tier puts the service to sleep after 15 idle minutes; waking takes about a minute.
const WAKE_TIMEOUT_MS = 90000;

const request = async (method, path, params) => {
  try {
    const response = await axios.request({
      method,
      url: baseUrl() + path,
      params,
      timeout: WAKE_TIMEOUT_MS,
      headers: { Authorization: `Bearer ${localStorage.getItem('token') || ''}` },
    });
    return response.data;
  } catch (error) {
    const status = error.response?.status;
    if (status === 401) notifySessionExpired();
    const message = error.response?.data?.error;
    const err = new Error(typeof message === 'string' && message
      ? message : 'The insights service is not reachable right now.');
    err.status = status;
    throw err;
  }
};

// Called once after login, like wakeAssistant: no login token or data is sent, and failures
// are ignored.
export const wakeInsights = async () => {
  if (!isInsightsConfigured()) return;
  try {
    await axios.get(`${baseUrl()}/health/live`, { timeout: WAKE_TIMEOUT_MS });
  } catch (error) {
    // The page shows its own message if the service is really down.
  }
};

export const listTraces = () => request('get', '/v1/traces');
export const getTrace = id => request('get', `/v1/traces/${encodeURIComponent(id)}`);
export const clearTraces = () => request('delete', '/v1/traces');
export const getUsageSummary = days => request('get', '/v1/usage', { days });
