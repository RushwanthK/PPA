import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import Insights from './Insights';
import { clearTraces, getTrace, getUsageSummary, listTraces } from '../services/insightsApi';

jest.mock('../services/insightsApi', () => ({
  listTraces: jest.fn(), getTrace: jest.fn(), clearTraces: jest.fn(), getUsageSummary: jest.fn(),
}));
jest.mock('recharts', () => {
  const Stub = () => null;
  return { Bar: Stub, BarChart: Stub, CartesianGrid: Stub, Legend: Stub, ResponsiveContainer: Stub, Tooltip: Stub, XAxis: Stub, YAxis: Stub };
});

const trip = {
  trip: 1, purpose: 'answer', provider: 'groq', ok: true, in: 1100, out: 90, ms: 700, estimated_in: 1000,
  parts: [{ part: 'rules', text: 'RULES TEXT', tokens: 400 }, { part: 'sources', text: 'SOURCE TEXT', tokens: 600 }],
  calls: [], reply: 'Pay it [S1].', provider_limits: { remaining_requests: 990, limit_requests: 1000 },
};
const helpTrace = {
  question: 'How do I pay my card?', mode: 'help', outcome: 'answered', latency_ms: 900, input_tokens: 1100, output_tokens: 90,
  answer: 'Pay it <b>now</b>.', stages: [{ name: 'Guardrails', status: 'passed', detail: '' }], trips: [trip], tools: [],
  retrieval: {
    vector: [{ chunk_id: 1, rank: 1, heading: 'Cards > Paying', similarity: 0.712 }], keyword: [],
    ranking: [
      { chunk_id: 1, rank: 1, heading: 'Cards > Paying', content: 'chunk one', tokens: 90, sent: true, source_id: 'S1', source_path: 'ppa/04.md', similarity: 0.712 },
      { chunk_id: 2, rank: 2, heading: 'Cards > Limits', content: 'chunk two', tokens: 95, sent: false, dropped_by: 'CONTEXT_MAX_TOKENS', source_path: 'ppa/04.md', similarity: null },
    ],
  },
  gate: { best: 0.712, threshold: 0.61, passed: true }, context: { used: 90, limit: 1800 },
};
const dataTrace = {
  question: 'Goa travel?', mode: 'my_data', outcome: 'answered', latency_ms: 900, input_tokens: 10, output_tokens: 1,
  answer: 'x', stages: [], trips: [{ ...trip, ok: false, status: 429, in: undefined, out: undefined }],
  tools: [{ trip: 1, name: 'query_transactions', asked: '{"terms":[]}', used: { must_match: ['goa'] }, changes: ['kept the first 6'],
    limits: ['30 of 45 matching rows listed'], error: null, sent_to_model: false,
    result: { title: 'Transactions', facts: { matched: 45 }, tables: [] } }],
};
const item = (id, t) => ({ request_id: id, question: t.question, mode: t.mode, outcome: t.outcome, input_tokens: 1, output_tokens: 1 });

beforeEach(() => {
  listTraces.mockResolvedValue([item('new', helpTrace), item('old', dataTrace)]);
  getTrace.mockImplementation(async id => ({ request_id: id, trace: id === 'new' ? helpTrace : dataTrace }));
});

test('shows the newest question with its search, gate, sent and dropped chunks, and tokens', async () => {
  render(<Insights />);
  const detail = await screen.findByRole('article');
  expect(within(detail).getByRole('heading', { name: 'How do I pay my card?' })).toBeInTheDocument();
  expect(within(detail).getByText('Pay it <b>now</b>.')).toBeInTheDocument();   // text, never HTML
  expect(within(detail).getByText('No words matched.')).toBeInTheDocument();
  expect(within(detail).getByText(/passed by 0.102/)).toBeInTheDocument();
  expect(within(detail).getByText('✓ Sent as S1')).toBeInTheDocument();
  expect(within(detail).getByText(/CONTEXT_MAX_TOKENS · ~95 tokens/)).toBeInTheDocument();
  expect(within(detail).getByText('+100 (+10%)')).toBeInTheDocument();
  expect(within(detail).getByText(/990 of 1,000 requests today/)).toBeInTheDocument();
});

test('an older My data question can be opened, with its cuts and a failed call', async () => {
  render(<Insights />);
  await userEvent.click(await screen.findByRole('button', { name: /Goa travel/ }));
  expect(await screen.findByText('30 of 45 matching rows listed')).toBeInTheDocument();
  expect(screen.getByText('kept the first 6')).toBeInTheDocument();
  expect(screen.getByText('Used by code only')).toBeInTheDocument();
  expect(screen.getByText(/Failed with HTTP 429/)).toBeInTheDocument();
});

describe('checking for new questions', () => {
  const pass = ms => act(async () => { jest.advanceTimersByTime(ms); });
  beforeEach(() => { jest.useFakeTimers(); listTraces.mockClear(); });
  afterEach(() => { jest.useRealTimers(); });

  test('stops completely when the page closes, as it does on logout', async () => {
    const { unmount } = render(<Insights />);
    await pass(0);                          // the first check is answered
    await pass(3000);
    expect(listTraces).toHaveBeenCalledTimes(2);
    unmount();
    await pass(60 * 60 * 1000);
    fireEvent.pointerMove(window);
    expect(listTraces).toHaveBeenCalledTimes(2);
  });

  test('pauses after 5 idle minutes and continues on activity', async () => {
    render(<Insights />);
    await pass(4 * 60 * 1000);
    fireEvent.keyDown(window);              // typing in the chat counts as activity
    await pass(4 * 60 * 1000);
    expect(screen.queryByText(/Paused/)).not.toBeInTheDocument();
    await pass(60 * 1000);
    expect(screen.getByText(/Paused after 5 minutes/)).toBeInTheDocument();
    const calls = listTraces.mock.calls.length;
    await pass(60 * 60 * 1000);
    expect(listTraces).toHaveBeenCalledTimes(calls);

    await act(async () => { fireEvent.pointerMove(window); });
    expect(listTraces).toHaveBeenCalledTimes(calls + 1);
    expect(screen.queryByText(/Paused/)).not.toBeInTheDocument();
  });

  test('a sleeping service gets one request, and the page says it is waking up', async () => {
    let wake;
    listTraces.mockImplementation(() => new Promise(resolve => { wake = () => resolve([]); }));
    render(<Insights />);
    await pass(60 * 1000);
    expect(listTraces).toHaveBeenCalledTimes(1);
    expect(screen.getByText(/waking up/)).toBeInTheDocument();
    await act(async () => { wake(); });
    expect(screen.getByText(/Ask the assistant something/)).toBeInTheDocument();
  });
});

test('questions can be cleared', async () => {
  clearTraces.mockResolvedValue('');
  render(<Insights />);
  await screen.findByRole('article');
  listTraces.mockResolvedValue([]);
  await userEvent.click(screen.getByRole('button', { name: 'Clear these questions' }));
  expect(await screen.findByText(/Ask the assistant something/)).toBeInTheDocument();
  expect(screen.queryByRole('article')).not.toBeInTheDocument();
});

test('says so when the service is down', async () => {
  listTraces.mockRejectedValue(new Error('The insights service is not reachable right now.'));
  render(<Insights />);
  expect(await screen.findByText('The insights service is not reachable right now.')).toBeInTheDocument();
});

test('usage shows totals and reloads for another period', async () => {
  getUsageSummary.mockResolvedValue({
    days: 14, questions: 12, input_tokens: 9000, output_tokens: 1000, average_tokens: 833, median_latency_ms: 1200,
    no_model_call: 2, per_day: [], outcomes: [{ name: 'answered', count: 12 }],
    providers: [{ name: 'gemini', calls: 1, failed: 0, tokens: 55 }], purposes: [], recent: [], truncated: false,
  });
  render(<Insights />);
  await userEvent.click(screen.getByRole('button', { name: 'Usage' }));
  expect(await screen.findByText('10,000')).toBeInTheDocument();
  expect(screen.getByText('Gemini')).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText('Period'), '30');
  await waitFor(() => expect(getUsageSummary).toHaveBeenLastCalledWith(30));
});
