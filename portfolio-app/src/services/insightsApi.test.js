import axios from 'axios';
import { wakeInsights } from './insightsApi';

jest.mock('axios', () => ({ __esModule: true, default: { get: jest.fn(), request: jest.fn() } }));

const before = process.env.REACT_APP_INSIGHTS_API_URL;
afterEach(() => {
  if (before === undefined) delete process.env.REACT_APP_INSIGHTS_API_URL;
  else process.env.REACT_APP_INSIGHTS_API_URL = before;
});

test('waking the service sends no login token, ignores failures, and does nothing when it is not set up', async () => {
  delete process.env.REACT_APP_INSIGHTS_API_URL;
  await wakeInsights();
  expect(axios.get).not.toHaveBeenCalled();

  process.env.REACT_APP_INSIGHTS_API_URL = 'http://insights.test/';
  localStorage.setItem('token', 'secret');
  axios.get.mockRejectedValue(new Error('asleep'));
  await expect(wakeInsights()).resolves.toBeUndefined();
  expect(axios.get).toHaveBeenCalledWith('http://insights.test/health/live', { timeout: 90000 });
});
