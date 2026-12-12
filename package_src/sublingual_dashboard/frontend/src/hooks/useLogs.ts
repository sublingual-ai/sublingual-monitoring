import { useEffect, useState } from 'react';
import { LLMRun, SessionRow } from '@/types/logs';
import { groupRunsIntoSessions } from '@/utils/sessionUtils';
import { API_BASE_URL } from '@/config';

const emptyLogs = { runs: [], sessions: [] };

async function loadLog(file: string, signal: AbortSignal): Promise<LLMRun[]> {
  const name = file.split(/[/\\]/).pop() || file;
  const query = new URLSearchParams({ filename: file });

  const response = await fetch(`${API_BASE_URL}/get_log?${query}`, { signal }).catch(() => {
    throw new Error(`Could not reach the server to load ${name}. Check that the dashboard server is running, then retry.`);
  });

  if (response.status === 404) {
    throw new Error(`${name} is no longer available. Refresh the log list to remove it from your selection.`);
  }

  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const reason = typeof body?.error === 'string' && body.error.trim()
      ? body.error
      : `The server returned HTTP ${response.status}.`;
    throw new Error(`${name}: ${reason}`);
  }

  try {
    const runs: LLMRun[] = await response.json();
    if (!Array.isArray(runs)) {
      throw new Error('Expected a list of runs');
    }

    for (const run of runs) {
      const choices = run?.response?.choices;
      if (
        !run?.response?.usage ||
        !Array.isArray(choices) ||
        choices.length === 0 ||
        choices.some(choice => typeof choice?.message?.role !== 'string')
      ) {
        throw new Error('Expected token usage and at least one response choice with a valid message');
      }
      run.response_texts = choices.map(choice => choice.message.content ?? '');
    }
    return runs;
  } catch (error) {
    if (!signal.aborted) console.error('Invalid log data:', file, error);
    throw new Error(`${name} contains invalid log data. Check the file or select a different log.`);
  }
}

export function useLogs(files: string | string[]) {
  const [data, setData] = useState<{ runs: LLMRun[]; sessions: SessionRow[] }>(emptyLogs);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const fileList = Array.isArray(files) ? files : files ? [files] : [];
    setError(null);

    if (fileList.length === 0) {
      setData(emptyLogs);
      setIsLoading(false);
      return;
    }

    const controller = new AbortController();
    const { signal } = controller;
    setIsLoading(true);

    Promise.all(fileList.map(file => loadLog(file, signal)))
      .then(results => {
        if (signal.aborted) return;

        const runs = results.flat();
        setData({ runs, sessions: groupRunsIntoSessions(runs) });
      })
      .catch(error => {
        if (signal.aborted) return;

        console.error('Error loading logs:', error);
        setError(error.message);
        setData(emptyLogs);
      })
      .finally(() => {
        if (!signal.aborted) setIsLoading(false);
      });

    return () => controller.abort();
  }, [files, attempt]);

  return { ...data, isLoading, error, retry: () => setAttempt(attempt => attempt + 1) };
}
