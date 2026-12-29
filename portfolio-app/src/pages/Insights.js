// AI Insights: what happened inside the assistant for the signed-in user's own questions.
//
// - Questions: live. Ask something in the chat panel and it appears here within seconds,
//   with every step: search, relevance gate, what was sent or dropped, model calls, tokens.
//   This detail lives in the insights service's memory only and expires.
// - Usage: totals over time from the AI service's audit log (counts only, no text).
//
// Everything is shown as plain text; nothing from a model or a transaction is rendered as HTML.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { clearTraces, getTrace, getUsageSummary, listTraces } from '../services/insightsApi';
import './Insights.css';

const POLL_MS = 3000;
// Checking for new questions keeps two Render services awake (this one and Flask) and uses
// their free hours, so it stops when the user has done nothing for this long.
const IDLE_MS = 5 * 60 * 1000;
const ACTIVITY = ['pointermove', 'pointerdown', 'keydown', 'wheel', 'touchstart'];
const SLOW_MS = 4000;

// "Loading…", then the reason when a sleeping service makes it slow.
const Loading = () => {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), SLOW_MS);
    return () => clearTimeout(timer);
  }, []);
  return <p role="status">{slow ? 'The insights service is waking up. This can take about a minute.' : 'Loading…'}</p>;
};

const OUTCOMES = {
  answered: 'Answered', insufficient_context: 'Not covered', refused_advice: 'Refused: advice',
  refused_scope: 'Refused: out of scope', ungrounded_blocked: 'Blocked: no source',
  llm_unavailable: 'AI unavailable', figures_only: 'Figures only', not_my_data: 'Not a data question',
  navigation: 'Page link', error: 'Error',
};
const PURPOSES = {
  answer: 'Write the answer', plan: 'Choose the lookup', pick: 'Pick rows by meaning', fix: 'Correct the lookup',
  narrow: 'Narrow the search', retry_empty: 'Search again',
};
// Colours follow the part, in a fixed order (validated for colour-blind readers on this surface).
const PARTS = [
  { key: 'rules', label: 'Rules', color: '#338ced' },
  { key: 'tool_menu', label: 'Tool menu', color: '#e76624' },
  { key: 'history', label: 'Earlier turns', color: '#00a888' },
  { key: 'question', label: 'Question', color: '#d28e05' },
  { key: 'data', label: 'Sources or rows', color: '#e24d8b' },
  { key: 'earlier_call', label: "Model's earlier call", color: '#0aac23' },
];
const partKey = part => (part === 'sources' || part === 'tool_result' ? 'data' : part);

const outcome = o => OUTCOMES[o] || o;
const mode = m => (m === 'my_data' ? 'My data' : 'Help');
const num = n => (n ?? 0).toLocaleString('en-IN');
const secs = ms => `${((ms || 0) / 1000).toFixed(1)} s`;
const provider = p => ({ groq: 'Groq', gemini: 'Gemini' }[p] || p || '–');
const time = iso => new Date(iso).toLocaleString('en-IN', {
  day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit',
});

const DataTable = ({ caption, columns, rows, empty = 'Nothing found.' }) => (
  <div className="insights-table-wrap">
    <table className="insights-table">
      {caption && <caption>{caption}</caption>}
      <thead><tr>{columns.map(c => <th key={c} scope="col">{c}</th>)}</tr></thead>
      <tbody>
        {rows.length === 0 && <tr><td colSpan={columns.length}>{empty}</td></tr>}
        {rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j}>{v ?? '–'}</td>)}</tr>)}
      </tbody>
    </table>
  </div>
);

const Section = ({ title, note, children }) => (
  <section className="insights-section">
    <h3>{title}</h3>
    {note && <p className="insights-note">{note}</p>}
    {children}
  </section>
);

// ---- One question ---------------------------------------------------------------------

const Gate = ({ gate }) => {
  const at = v => `${Math.min(100, Math.max(0, v * 100))}%`;
  const margin = gate.best - gate.threshold;
  return (
    <Section title="Relevance gate">
      <p>
        Best similarity <strong>{gate.best.toFixed(3)}</strong>, threshold <strong>{gate.threshold}</strong>:{' '}
        {gate.passed ? 'passed' : 'stopped'} by {Math.abs(margin).toFixed(3)}.
        {!gate.passed && ' No model call was made.'}
      </p>
      <div className="insights-gate" aria-hidden="true">
        <div className="insights-gate-fill" style={{ width: at(gate.best) }} />
        <div className="insights-gate-line" style={{ left: at(gate.threshold) }} />
      </div>
      <div className="insights-gate-scale" aria-hidden="true"><span>0</span><span>1</span></div>
    </Section>
  );
};

const HelpDetail = ({ trace }) => {
  const { retrieval, gate, context } = trace;
  if (!retrieval) return null;
  const sent = retrieval.ranking.filter(r => r.sent).length;
  return (
    <>
      <div className="insights-pair">
        <Section title="Vector search, top 5" note="Closest in meaning. Similarity runs from 0 to 1.">
          <DataTable columns={['#', 'Section', 'Similarity']}
            rows={retrieval.vector.map(r => [r.rank, r.heading, r.similarity.toFixed(3)])} />
        </Section>
        <Section title="Keyword search, top 5" note="Matching words. Only the order is used, not the score.">
          <DataTable columns={['#', 'Section', 'Score']} empty="No words matched."
            rows={retrieval.keyword.map(r => [r.rank, r.heading, r.score.toFixed(3)])} />
        </Section>
      </div>
      {gate && <Gate gate={gate} />}
      <Section title="Chunks sent and dropped"
        note={context
          ? `${sent} sent, about ${num(context.used)} of ${num(context.limit)} tokens. Chunks are sent whole or not at all.`
          : 'Nothing was sent to the model.'}>
        {retrieval.ranking.map(r => (
          <details key={r.chunk_id} className="insights-item">
            <summary>
              <span className={`insights-tag ${r.sent ? 'sent' : 'dropped'}`}>
                {r.sent ? `✓ Sent as ${r.source_id}` : '✕ Dropped'}
              </span>
              <span className="insights-item-title">{r.heading}</span>
              <span className="insights-dim">
                {r.dropped_by ? `${r.dropped_by} · ` : ''}~{num(r.tokens)} tokens
              </span>
            </summary>
            <p className="insights-dim">
              {r.source_path} · rank {r.rank}
              {r.similarity != null && ` · similarity ${r.similarity.toFixed(3)}`}
              {r.keyword_rank && ` · keyword rank ${r.keyword_rank}`}
            </p>
            <pre>{r.content}</pre>
          </details>
        ))}
      </Section>
    </>
  );
};

const ToolCall = ({ tool }) => (
  <div className="insights-block">
    <h4>{tool.name}</h4>
    {tool.error && <p className="insights-error">{tool.error}</p>}
    <div className="insights-pair">
      <div><h5>The model asked for</h5><pre>{tool.asked}</pre></div>
      <div><h5>The code ran</h5><pre>{tool.used ? JSON.stringify(tool.used, null, 2) : 'Not run: the request was invalid.'}</pre></div>
    </div>
    {tool.changes.length > 0 && (
      <><h5>Changed by code</h5><ul>{tool.changes.map(c => <li key={c}>{c}</li>)}</ul></>
    )}
    {tool.limits.length > 0 && (
      <><h5>Cut or left out</h5><ul>{tool.limits.map(c => <li key={c}>{c}</li>)}</ul></>
    )}
    {tool.result && (
      <details className="insights-item">
        <summary>
          <span className={`insights-tag ${tool.sent_to_model ? 'sent' : ''}`}>
            {tool.sent_to_model ? '✓ Sent to the model' : 'Used by code only'}
          </span>
          <span className="insights-item-title">{tool.result.title}: figures and rows</span>
        </summary>
        <DataTable columns={['Figure', 'Value']}
          rows={Object.entries(tool.result.facts).map(([k, v]) => [k.replace(/_/g, ' '), String(v)])} />
        {tool.result.tables.map(t => (
          <DataTable key={t.title} caption={t.title} columns={t.columns} rows={t.rows} />
        ))}
      </details>
    )}
  </div>
);

const MyDataDetail = ({ trace }) => (
  <>
    {trace.history?.length > 0 && (
      <Section title="Earlier turns sent" note="Context for follow-up questions. The browser sends at most 3 turns and shortens each answer to 450 characters before its search line.">
        {trace.history.map((h, i) => (
          <details key={i} className="insights-item">
            <summary>
              <span className={`insights-tag ${h.cut ? 'dropped' : 'sent'}`}>{h.cut ? '✕ Cut' : '✓ Whole'}</span>
              <span className="insights-item-title">{h.question}</span>
              <span className="insights-dim">{num(h.answer.length)} of {num(h.answer_chars)} characters</span>
            </summary>
            <pre>{h.answer}</pre>
          </details>
        ))}
      </Section>
    )}
    {trace.tools.length > 0 && (
      <Section title="Data lookups" note="The model fills in a request; the code checks it, runs it and does the arithmetic.">
        {trace.tools.map((t, i) => <ToolCall key={i} tool={t} />)}
      </Section>
    )}
  </>
);

const Trip = ({ trip, index }) => {
  const groups = PARTS.map(p => ({
    ...p, tokens: trip.parts.filter(x => partKey(x.part) === p.key).reduce((sum, x) => sum + x.tokens, 0),
  })).filter(p => p.tokens > 0);
  const gap = trip.ok ? trip.in - trip.estimated_in : null;
  return (
    <div className="insights-block">
      <h4>
        Call {index + 1}: {PURPOSES[trip.purpose] || trip.purpose}
        <span className="insights-dim"> · {provider(trip.provider)}{trip.model ? ` ${trip.model}` : ''}
          {trip.ms != null ? ` · ${secs(trip.ms)}` : ''}</span>
      </h4>
      {!trip.ok && (
        <p className="insights-error">✕ Failed{trip.status ? ` with HTTP ${trip.status}` : ': no reply'}. No tokens were reported.</p>
      )}
      <div className="insights-stack" aria-hidden="true">
        {groups.map(p => (
          <div key={p.key} style={{ flexGrow: p.tokens, background: p.color }} title={`${p.label}: about ${num(p.tokens)} tokens`} />
        ))}
      </div>
      <ul className="insights-legend">
        {groups.map(p => (
          <li key={p.key}><i style={{ background: p.color }} />{p.label} <strong>{num(p.tokens)}</strong></li>
        ))}
      </ul>
      <DataTable columns={['Input, our estimate', 'Input, reported', 'Difference', 'Output, reported']}
        rows={[[num(trip.estimated_in), trip.ok ? num(trip.in) : null,
          gap == null ? null : `${gap > 0 ? '+' : ''}${num(gap)} (${gap > 0 ? '+' : ''}${Math.round((gap * 100) / trip.estimated_in)}%)`,
          trip.ok ? num(trip.out) : null]]} />
      {trip.provider_limits && (
        <p className="insights-dim">
          {provider(trip.provider)} limits left after this call:{' '}
          {[['requests', 'today'], ['tokens', 'this minute']]
            .filter(([k]) => trip.provider_limits[`remaining_${k}`] != null)
            .map(([k, when]) => `${num(trip.provider_limits[`remaining_${k}`])} of ${num(trip.provider_limits[`limit_${k}`])} ${k} ${when}`)
            .join(', ')}
        </p>
      )}
      <details className="insights-item">
        <summary><span className="insights-item-title">Read exactly what was sent and what came back</span></summary>
        {trip.parts.map((p, i) => (
          <div key={i}>
            <h5>{PARTS.find(x => x.key === partKey(p.part))?.label} · ~{num(p.tokens)} tokens</h5>
            <pre>{p.text}</pre>
          </div>
        ))}
        {trip.ok && (
          <><h5>Reply{trip.finish_reason ? ` (ended: ${trip.finish_reason})` : ''}</h5>
            <pre>{[trip.reply, ...trip.calls.map(c => `${c.name}(${c.arguments})`)].filter(Boolean).join('\n') || '(empty)'}</pre></>
        )}
      </details>
    </div>
  );
};

const Quota = ({ trace }) => {
  const { quota, usage_after: after } = trace;
  if (!quota) return null;
  const limit = n => (quota.enforced ? num(n) : `${num(n)} (not enforced)`);
  return (
    <Section title="Quota">
      <DataTable columns={['', 'Before this question', 'After', 'Daily limit']} rows={[
        ['Your questions', num(quota.requests_used - 1), after && num(after.requests_used), limit(quota.requests_limit)],
        ['Your tokens', num(quota.tokens_used_before), after && num(after.tokens_used), limit(quota.tokens_limit)],
      ]} />
      {after && (
        <p className="insights-dim">
          {after.token_budget_left_pct}% of {after.token_budget_source === 'groq_free_tier' ? "Groq's free daily tokens" : 'your daily tokens'} left.
          Resets {time(after.resets_at)}.
          {after.token_budget_source === 'groq_free_tier' && after.groq_requests_limit > 0 && (
            ` Groq requests in the last 24 hours, all users: ${num(after.groq_requests_used)} of ${num(after.groq_requests_limit)}.`
          )}
        </p>
      )}
    </Section>
  );
};

const TraceDetail = ({ entry }) => {
  const { trace } = entry;
  return (
    <article className="insights-detail" aria-label="Question details">
      <h2>{trace.question}</h2>
      <p className="insights-dim">
        {mode(trace.mode)} · {outcome(trace.outcome)} · {secs(trace.latency_ms)} · {trace.trips.length}{' '}
        {trace.trips.length === 1 ? 'model call' : 'model calls'} · {num(trace.input_tokens)} in, {num(trace.output_tokens)} out
      </p>
      {trace.answer && <p className="insights-answer">{trace.answer}</p>}
      <ol className="insights-steps" aria-label="Steps">
        {trace.stages.map((s, i) => (
          <li key={i} className={s.status}>
            <strong>{{ passed: '✓', stopped: '■', failed: '✕' }[s.status]} {s.name}</strong>
            <span>{s.status === 'stopped' ? `Stopped here: ${OUTCOMES[s.detail] || s.detail}` : s.detail}</span>
          </li>
        ))}
      </ol>
      {trace.mode === 'my_data' ? <MyDataDetail trace={trace} /> : <HelpDetail trace={trace} />}
      <Section title="Model calls and tokens"
        note={trace.trips.length
          ? 'Our estimate counts about 4 characters per token. The reported number is what the provider counts.'
          : 'No model was called, so this question used no model tokens.'}>
        {trace.trips.map((t, i) => <Trip key={i} trip={t} index={i} />)}
      </Section>
      <Quota trace={trace} />
      {trace.controls && (
        <details className="insights-item insights-controls">
          <summary><span className="insights-item-title">Settings behind each limit</span></summary>
          <DataTable columns={['Setting', 'Value', 'What it controls', 'Where to change it']}
            rows={trace.controls.filter(c => c.mode === 'both' || c.mode === trace.mode)
              .map(c => [c.name, c.value, c.governs, c.where])} />
        </details>
      )}
    </article>
  );
};

const Questions = () => {
  const [items, setItems] = useState(null);
  const [picked, setPicked] = useState(null);   // null = follow the newest question
  const [entry, setEntry] = useState(null);
  const [error, setError] = useState('');
  const [paused, setPaused] = useState(false);
  const asking = useRef(false);

  const refresh = useCallback(async () => {
    if (asking.current) return;   // the last check is still waiting, e.g. for a service to wake
    asking.current = true;
    try {
      setItems(await listTraces());
      setError('');
    } catch (e) {
      setError(e.message);
    } finally {
      asking.current = false;
    }
  }, []);

  useEffect(() => {
    refresh();
    let lastActive = Date.now();
    let idle = false;
    const active = () => {
      if (document.hidden) return;
      lastActive = Date.now();
      if (idle) {
        idle = false;
        setPaused(false);
        refresh();
      }
    };
    const timer = setInterval(() => {
      if (document.hidden || idle) return;
      if (Date.now() - lastActive >= IDLE_MS) {
        idle = true;
        setPaused(true);
      } else {
        refresh();
      }
    }, POLL_MS);
    ACTIVITY.forEach(name => window.addEventListener(name, active, { passive: true }));
    document.addEventListener('visibilitychange', active);
    // Leaving the page, and logging out, end here: nothing keeps running.
    return () => {
      clearInterval(timer);
      ACTIVITY.forEach(name => window.removeEventListener(name, active));
      document.removeEventListener('visibilitychange', active);
    };
  }, [refresh]);

  const wanted = items?.some(i => i.request_id === picked) ? picked : items?.[0]?.request_id;
  useEffect(() => {
    if (!wanted) { setEntry(null); return undefined; }
    let current = true;
    getTrace(wanted).then(e => { if (current) setEntry(e); }).catch(e => { if (current) setError(e.message); });
    return () => { current = false; };
  }, [wanted]);

  const clear = async () => {
    try { await clearTraces(); setPicked(null); await refresh(); } catch (e) { setError(e.message); }
  };

  if (!items) return error ? <p role="status">{error}</p> : <Loading />;
  return (
    <>
      {paused && <p className="insights-note" role="status">Paused after 5 minutes without activity. Move the mouse or tap to continue.</p>}
      {error && <p className="insights-error" role="alert">{error}</p>}
      {items.length === 0 ? (
        <p className="insights-empty">Ask the assistant something. Your question appears here with every step it went through.</p>
      ) : (
        <div className="insights-live">
          <div>
            <ul className="insights-list" aria-label="Recent questions">
              {items.map(i => (
                <li key={i.request_id}>
                  <button type="button" aria-pressed={i.request_id === wanted}
                    onClick={() => setPicked(i.request_id === items[0].request_id ? null : i.request_id)}>
                    <span>{i.question}</span>
                    <small>{mode(i.mode)} · {outcome(i.outcome)} · {num(i.input_tokens + i.output_tokens)} tokens</small>
                  </button>
                </li>
              ))}
            </ul>
            <p className="insights-dim">Kept in memory for up to 4 hours, visible only to you.</p>
            <button type="button" className="insights-plain" onClick={clear}>Clear these questions</button>
          </div>
          {entry && <TraceDetail entry={entry} />}
        </div>
      )}
    </>
  );
};

// ---- Usage over time ----------------------------------------------------------------------

const dayLabel = d => new Date(`${d}T00:00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' });

const DayChart = ({ title, data, series }) => (
  <Section title={title}>
    <ResponsiveContainer width="100%" height={220}>
      <BarChart data={data} maxBarSize={24}>
        <CartesianGrid vertical={false} stroke="var(--border-soft)" />
        <XAxis dataKey="day" tickFormatter={dayLabel} stroke="var(--border-color)" tick={{ fill: 'var(--text-muted)', fontSize: 12 }} minTickGap={24} />
        <YAxis allowDecimals={false} width={56} tickFormatter={num} stroke="var(--border-color)" tick={{ fill: 'var(--text-muted)', fontSize: 12 }} />
        <Tooltip labelFormatter={dayLabel} formatter={num} cursor={{ fill: 'var(--surface-hover)' }}
          contentStyle={{ background: 'var(--surface-elevated)', border: '1px solid var(--border-color)' }}
          itemStyle={{ color: 'var(--text-color)' }} />
        {series.length > 1 && <Legend formatter={v => <span style={{ color: 'var(--text-muted)' }}>{v}</span>} />}
        {series.map(s => (
          <Bar key={s.key} dataKey={s.key} name={s.name} stackId="day" fill={s.color}
            stroke="var(--surface-color)" strokeWidth={1} isAnimationActive={false} />
        ))}
      </BarChart>
    </ResponsiveContainer>
  </Section>
);

const Usage = () => {
  const [days, setDays] = useState(14);
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const request = useRef(0);

  useEffect(() => {
    const mine = ++request.current;
    getUsageSummary(days)
      .then(d => { if (mine === request.current) { setData(d); setError(''); } })
      .catch(e => { if (mine === request.current) setError(e.message); });
    return () => { request.current += 1; };
  }, [days]);

  return (
    <>
      <label className="insights-filter">
        Period{' '}
        <select value={days} onChange={e => setDays(Number(e.target.value))}>
          {[7, 14, 30, 90].map(d => <option key={d} value={d}>Last {d} days</option>)}
        </select>
      </label>
      {error && <p className="insights-error" role="alert">{error}</p>}
      {!data ? !error && <Loading /> : (
        <>
          {data.truncated && <p className="insights-note">Only your latest 1,000 questions are counted.</p>}
          <dl className="insights-figures">
            {[['Questions', num(data.questions)], ['Tokens', num(data.input_tokens + data.output_tokens)],
              ['Tokens per question', num(data.average_tokens)], ['Typical time', secs(data.median_latency_ms)],
              ['No model call', num(data.no_model_call)]].map(([k, v]) => (
                <div key={k}><dt>{k}</dt><dd>{v}</dd></div>
            ))}
          </dl>
          <div className="insights-pair">
            <DayChart title="Questions per day" data={data.per_day} series={[
              { key: 'help', name: 'Help', color: '#338ced' }, { key: 'my_data', name: 'My data', color: '#e76624' }]} />
            <DayChart title="Tokens per day" data={data.per_day} series={[{ key: 'tokens', name: 'Tokens', color: '#338ced' }]} />
          </div>
          <div className="insights-pair">
            <Section title="How questions ended">
              <DataTable columns={['Result', 'Questions']} rows={data.outcomes.map(o => [outcome(o.name), num(o.count)])} />
            </Section>
            <Section title="Model calls by provider" note="Help questions asked before 27 December 2026 have no call records, so these totals can be lower than the ones above.">
              <DataTable columns={['Provider', 'Calls', 'Failed', 'Tokens']}
                rows={data.providers.map(p => [provider(p.name), num(p.calls), num(p.failed), num(p.tokens)])} />
              <DataTable columns={['Purpose', 'Calls', 'Tokens']}
                rows={data.purposes.map(p => [PURPOSES[p.name] || p.name, num(p.calls), num(p.tokens)])} />
            </Section>
          </div>
          <Section title="Latest questions" note="The audit log stores counts only, so the question text is not here.">
            <DataTable columns={['When', 'Mode', 'Result', 'Provider', 'Best similarity', 'Calls', 'Input', 'Output', 'Time']}
              rows={data.recent.map(r => [time(r.created_at), mode(r.mode), outcome(r.outcome), provider(r.provider),
                r.top_similarity?.toFixed(3), num(r.model_calls), num(r.input_tokens), num(r.output_tokens), secs(r.latency_ms)])} />
          </Section>
        </>
      )}
    </>
  );
};

export default function Insights() {
  const [view, setView] = useState('questions');
  return (
    <div className="insights">
      <h1>AI Insights</h1>
      <div className="insights-views" role="group" aria-label="View">
        {[['questions', 'Questions'], ['usage', 'Usage']].map(([key, label]) => (
          <button key={key} type="button" aria-pressed={view === key} onClick={() => setView(key)}>{label}</button>
        ))}
      </div>
      {view === 'questions' ? <Questions /> : <Usage />}
    </div>
  );
}
