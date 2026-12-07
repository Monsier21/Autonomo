import { tr, srv } from './i18n';
const TOKEN_KEY = 'gt_token';

export const getToken = () => localStorage.getItem(TOKEN_KEY);
export const setToken = (t) => localStorage.setItem(TOKEN_KEY, t);
export const clearToken = () => localStorage.removeItem(TOKEN_KEY);

const authHeader = () => {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
};

async function parse(res) {
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(srv(data.error) || tr("api.request_error_http", { status: res.status, p1: res.status >= 500 ? tr("api.the_server_is_unavailable_or") : '' }));
    err.status = res.status;
    throw err;
  }
  return data;
}

async function request(path, options = {}) {
  const res = await fetch(`/api${path}`, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...authHeader() },
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  return parse(res);
}

// Form submission with files (multipart): the browser sets Content-Type itself
async function requestForm(path, formData) {
  const res = await fetch(`/api${path}`, { method: 'POST', headers: authHeader(), body: formData });
  return parse(res);
}

// Files are served only with a token, so download them as a blob
async function requestBlob(path) {
  const res = await fetch(`/api${path}`, { headers: authHeader() });
  if (!res.ok) throw new Error(tr("api.could_not_load_the_file"));
  return res.blob();
}

export const api = {
  register: (username, password) => request('/auth/register', { method: 'POST', body: { username, password } }),
  login: (username, password) => request('/auth/login', { method: 'POST', body: { username, password } }),
  settings: () => request('/settings'),
  saveGameLayout: (order, favorites) => request('/games/layout', { method: 'PUT', body: { order, favorites } }),
  saveSettings: (fee_percent, rub_to_uah, usd_rate) =>
    request('/settings', { method: 'PUT', body: { fee_percent, rub_to_uah, usd_rate } }),
  saveServerRate: (game, server, rate) => request('/server-rate', { method: 'PUT', body: { game, server, rate } }),
  setAccountServer: (id, server) => request(`/accounts/${id}/server`, { method: 'PUT', body: { server } }),
  renameServer: (game, from, to) => request('/servers/rename', { method: 'PUT', body: { game, from, to } }),
  saveGameFee: (game, fee_percent, rate, rate_unit, rate_currency) =>
    request('/game-fee', { method: 'PUT', body: { game, fee_percent, rate, rate_unit, rate_currency } }),
  deleteGame: (game) => request(`/games?game=${encodeURIComponent(game)}`, { method: 'DELETE' }),
  accounts: () => request('/accounts'),
  addAccount: (body) => request('/accounts', { method: 'POST', body }),
  deleteAccount: (id) => request(`/accounts/${id}`, { method: 'DELETE' }),
  setCurrency: (id, name, amount) =>
    request(`/accounts/${id}/currencies`, { method: 'PUT', body: { name, amount } }),
  deleteCurrency: (id, cid) => request(`/accounts/${id}/currencies/${cid}`, { method: 'DELETE' }),
  sales: () => request('/sales'),
  sell: (formData) => requestForm('/sales', formData),
  deleteSale: (id) => request(`/sales/${id}`, { method: 'DELETE' }),
  diamondsRequest: () => request('/diamonds/request', { method: 'POST' }),
  cycleRequest: () => request('/cycle/request', { method: 'POST' }),
  cycleStatus: () => request('/cycle/status'),
  agentCommand: (kind, args) => request('/agent/commands', { method: 'POST', body: args ? { kind, args } : { kind } }),
  offSchedule: () => request('/offline-schedule'),
  offScheduleAdd: (body) => request('/offline-schedule', { method: 'POST', body }),
  offScheduleSet: (id, body) => request(`/offline-schedule/${id}`, { method: 'PUT', body }),
  offScheduleDel: (id) => request(`/offline-schedule/${id}`, { method: 'DELETE' }),
  agentStatus: () => request('/agent/status'),
  pcAccounts: () => request('/pc/accounts'),
  pcAccountSet: (id, body) => request(`/pc/accounts/${id}`, { method: 'POST', body }),
  aiAgents: () => request('/ai/agents'),
  aiSetLevel: (agent, level) => request(`/ai/agents/${encodeURIComponent(agent)}/level`, { method: 'POST', body: { level } }),
  aiDecisions: () => request('/ai/decisions'),
  aiJudge: (id, body) => request(`/ai/decisions/${id}`, { method: 'POST', body }),
  aiForget: (id) => request(`/ai/decisions/${id}`, { method: 'DELETE' }),
  aiRules: () => request('/ai/rules'),
  collectorSkills: () => request('/collector/skills'),
  collectorSkillSet: (body) => request('/collector/skills', { method: 'POST', body }),
  scenarios: () => request('/scenarios'),
  scenarioSet: (body) => request('/scenarios', { method: 'POST', body }),
  aiRuleDelete: (id) => request(`/ai/rules/${id}`, { method: 'DELETE' }),
  agentRuns: () => request('/agent/runs'),
  scoreboard: () => request('/scoreboard'),
  agentRun: (id) => request(`/agent/runs/${id}`),
  diamondsStatus: () => request('/diamonds/status'),
  diamondsReport: (id) => request('/diamonds/report' + (id ? `?id=${id}` : '')),
  diamondsReports: () => request('/diamonds/reports'),
  saleFile: (saleId, fileId) => requestBlob(`/sales/${saleId}/files/${fileId}`),
  undoSale: (id) => request(`/sales/${id}/undo`, { method: 'POST' }),
  accountHistory: (id) => request(`/accounts/${id}/history`),
  exportData: () => requestBlob('/export'),
  importData: (data) => request('/import', { method: 'POST', body: data }),
};
