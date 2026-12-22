import { type FormEvent, useEffect, useState } from 'react';
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  Copy,
  ExternalLink,
  Globe,
  HelpCircle,
  KeyRound,
  Link2,
  Loader2,
  LogOut,
  ShieldCheck,
  X,
} from 'lucide-react';
import { ApiError, copyTextToClipboard } from '../api';
import type {
  XConnectionStatus,
  XOAuthHost,
  XOAuthStartOptions,
  XOAuthStartResponse,
  XVerifyResponse,
} from '../types';

type XAuthTab = 'oauth2' | 'oauth1';

const REQUIRED_OAUTH2_SCOPES = [
  'tweet.read',
  'tweet.write',
  'users.read',
  'media.write',
  'offline.access',
] as const;

const OAUTH1_ENV_VARS = [
  { key: 'PRED17_X_API_KEY', label: 'Consumer / API Key' },
  { key: 'PRED17_X_API_SECRET', label: 'Consumer / API Key Secret' },
  { key: 'PRED17_X_ACCESS_TOKEN', label: 'User Access Token (Read & Write)' },
  { key: 'PRED17_X_ACCESS_TOKEN_SECRET', label: 'User Access Token Secret' },
] as const;

const DEFAULT_CALLBACK_URL = 'http://127.0.0.1:8000/api/x/oauth/callback';

const DEFAULT_CALLBACK_PRESETS = [
  'http://localhost:8000/api/x/oauth/callback',
  'http://lvh.me:8000/api/x/oauth/callback',
  'http://127.0.0.1:8000/api/x/oauth/callback',
] as const;

interface XConnectModalProps {
  open: boolean;
  xStatus: XConnectionStatus | null;
  onClose: () => void;
  onVerify: () => Promise<XVerifyResponse>;
  onStartOAuth: (options?: XOAuthStartOptions) => Promise<XOAuthStartResponse>;
  onCompleteOAuthCallback: (callbackUrl: string) => Promise<XConnectionStatus>;
  onDisconnect: () => Promise<void>;
}

function formatHandle(username: string | null | undefined): string | null {
  if (!username) return null;
  const cleaned = username.trim().replace(/^@/, '');
  return cleaned ? `@${cleaned}` : null;
}

function formatAuthModeLabel(mode: XConnectionStatus['auth_mode'] | undefined): string {
  if (mode === 'oauth2') return 'OAuth 2.0';
  if (mode === 'oauth1') return 'OAuth 1.0a';
  return 'X API';
}

function formatCallbackPreset(url: string): { label: string; slug: string; recommended: boolean } {
  try {
    const parsed = new URL(url);
    const hostPort = parsed.port ? `${parsed.hostname}:${parsed.port}` : parsed.hostname;
    if (parsed.hostname === 'lvh.me') {
      return {
        label: `${hostPort} (Recommended if X blocks localhost)`,
        slug: 'lvh-me',
        recommended: true,
      };
    }
    if (parsed.hostname === 'localhost') {
      return { label: hostPort, slug: 'localhost', recommended: false };
    }
    if (parsed.hostname === '127.0.0.1') {
      return { label: hostPort, slug: '127-0-0-1', recommended: false };
    }
    const slug = parsed.hostname.replace(/[^a-z0-9]+/gi, '-').toLowerCase() || 'custom';
    return { label: hostPort, slug, recommended: false };
  } catch {
    return { label: url, slug: 'custom', recommended: false };
  }
}

export function XConnectModal({
  open,
  xStatus,
  onClose,
  onVerify,
  onStartOAuth,
  onCompleteOAuthCallback,
  onDisconnect,
}: XConnectModalProps) {
  const [activeTab, setActiveTab] = useState<XAuthTab>('oauth2');
  const [selectedCallbackUrl, setSelectedCallbackUrl] = useState<string>(DEFAULT_CALLBACK_URL);
  const [userPickedCallback, setUserPickedCallback] = useState(false);
  const [includeMediaScope, setIncludeMediaScope] = useState(true);
  const [authHost, setAuthHost] = useState<XOAuthHost>('x.com');
  const [troubleshootOpen, setTroubleshootOpen] = useState(false);
  const [manualCallbackUrl, setManualCallbackUrl] = useState('');
  const [completingCallback, setCompletingCallback] = useState(false);
  const [copiedCallback, setCopiedCallback] = useState(false);
  const [verifying, setVerifying] = useState(false);
  const [verifyResult, setVerifyResult] = useState<XVerifyResponse | null>(null);
  const [startingOAuth, setStartingOAuth] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setActiveTab(xStatus?.auth_mode === 'oauth1' && xStatus.connected ? 'oauth1' : 'oauth2');
    setSelectedCallbackUrl(xStatus?.callback_url?.trim() || DEFAULT_CALLBACK_URL);
    setUserPickedCallback(false);
    setIncludeMediaScope(true);
    setAuthHost('x.com');
    setTroubleshootOpen(false);
    setManualCallbackUrl('');
    setCompletingCallback(false);
    setStartingOAuth(false);
    setVerifyResult(null);
    setActionError(null);
    setCopiedCallback(false);
  }, [open]);

  useEffect(() => {
    if (!open || userPickedCallback) return;
    const nextCallback = xStatus?.callback_url?.trim();
    if (nextCallback) {
      setSelectedCallbackUrl(nextCallback);
    }
  }, [open, userPickedCallback, xStatus?.callback_url]);

  const busy = startingOAuth || disconnecting || completingCallback;

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !busy) {
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, busy, onClose]);

  if (!open) return null;

  const callbackUrl = selectedCallbackUrl.trim() || xStatus?.callback_url?.trim() || DEFAULT_CALLBACK_URL;
  const callbackPresets = (() => {
    const raw =
      xStatus?.callback_presets && xStatus.callback_presets.length > 0
        ? xStatus.callback_presets
        : [...DEFAULT_CALLBACK_PRESETS];
    const seen = new Set<string>();
    const list: string[] = [];
    for (const candidate of raw) {
      const trimmed = candidate.trim();
      if (trimmed && !seen.has(trimmed)) {
        seen.add(trimmed);
        list.push(trimmed);
      }
    }
    const configured = xStatus?.callback_url?.trim();
    if (configured && !seen.has(configured)) {
      list.unshift(configured);
    }
    return list;
  })();

  const connectedHandle = formatHandle(xStatus?.username);
  const isConnected = Boolean(xStatus?.connected);
  const isOAuth2Connected = isConnected && xStatus?.auth_mode === 'oauth2';

  const missingVars = xStatus?.missing_env_vars ?? [];
  const oauth1VarKeys = OAUTH1_ENV_VARS.map((item) => item.key);
  const hasSpecificOAuth1Missing = oauth1VarKeys.some((k) => missingVars.includes(k));

  const isOAuth1VarSet = (envKey: string): boolean => {
    if (xStatus?.oauth1_configured) return true;
    if (hasSpecificOAuth1Missing) return !missingVars.includes(envKey);
    return false;
  };

  const handleSelectPreset = (presetUrl: string) => {
    setSelectedCallbackUrl(presetUrl);
    setUserPickedCallback(true);
    setCopiedCallback(false);
    setActionError(null);
  };

  const handleCopyCallback = async () => {
    const ok = await copyTextToClipboard(callbackUrl);
    if (ok) {
      setCopiedCallback(true);
      window.setTimeout(() => setCopiedCallback(false), 2000);
    }
  };

  const handleStartOAuthClick = async () => {
    if (startingOAuth || completingCallback) return;
    setStartingOAuth(true);
    setActionError(null);
    try {
      const resp = await onStartOAuth({
        redirect_uri: callbackUrl,
        include_media_scope: includeMediaScope,
        auth_host: authHost,
      });
      if (resp.authorize_url) {
        window.location.assign(resp.authorize_url);
      } else {
        setActionError('Backend did not return an X authorization URL.');
        setStartingOAuth(false);
      }
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : 'Could not start X OAuth 2.0 flow';
      setActionError(msg);
      setStartingOAuth(false);
    }
  };

  const handleCompleteCallbackSubmit = async (e?: FormEvent) => {
    if (e) e.preventDefault();
    const trimmed = manualCallbackUrl.trim();
    if (!trimmed || completingCallback || startingOAuth) return;
    setCompletingCallback(true);
    setActionError(null);
    try {
      const updated = await onCompleteOAuthCallback(trimmed);
      setManualCallbackUrl('');
      setVerifyResult({
        ok: updated.connected,
        auth_mode: updated.auth_mode,
        username: updated.username,
        name: updated.name,
        user_id: updated.user_id,
        error: updated.connected ? null : 'OAuth callback completed without an active session.',
      });
    } catch (err) {
      const msg =
        err instanceof ApiError ? err.message : 'Could not complete X OAuth 2.0 callback';
      setActionError(msg);
    } finally {
      setCompletingCallback(false);
    }
  };

  const handleVerifyClick = async () => {
    if (verifying) return;
    setVerifying(true);
    setActionError(null);
    try {
      const res = await onVerify();
      setVerifyResult(res);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : 'Could not verify X connection';
      setVerifyResult({
        ok: false,
        auth_mode: xStatus?.auth_mode ?? 'none',
        username: null,
        name: null,
        user_id: null,
        error: msg,
      });
    } finally {
      setVerifying(false);
    }
  };

  const handleDisconnectClick = async () => {
    if (disconnecting) return;
    setDisconnecting(true);
    setActionError(null);
    try {
      await onDisconnect();
      setVerifyResult(null);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : 'Could not disconnect X account';
      setActionError(msg);
    } finally {
      setDisconnecting(false);
    }
  };

  const verifiedHandle = formatHandle(verifyResult?.username);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      role="presentation"
    >
      <div
        className="fixed inset-0 bg-black/75 backdrop-blur-[2px]"
        onClick={() => {
          if (!busy) onClose();
        }}
        aria-hidden="true"
      />

      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="x-connect-modal-title"
        data-testid="x-connect-modal"
        className="relative z-10 flex max-h-[90vh] w-full max-w-[560px] flex-col overflow-hidden rounded-2xl border border-[#D4AF37]/30 bg-[var(--surface-card)] shadow-2xl"
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-3 border-b border-[var(--border-subtle)] bg-[var(--surface-panel)] px-5 py-4">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-[#D4AF37]/35 bg-[#D4AF37]/12 text-[13px] font-bold text-[#E8C96D]">
                𝕏
              </span>
              <h2
                id="x-connect-modal-title"
                className="text-[15.5px] font-semibold text-[var(--text-primary)]"
              >
                Connect X Account
              </h2>
            </div>

            {/* Live Status Header Pills */}
            <div
              className="mt-2.5 flex flex-wrap items-center gap-2"
              data-testid="x-connect-status-header"
            >
              {isConnected ? (
                <span className="inline-flex items-center gap-1.5 rounded-full border border-[#34D399]/35 bg-[#34D399]/12 px-2.5 py-0.5 text-[11.5px] font-medium text-[#34D399]">
                  <span className="h-1.5 w-1.5 rounded-full bg-[#34D399]" aria-hidden="true" />
                  <span>
                    {connectedHandle ? `${connectedHandle} · ` : ''}
                    Connected via {formatAuthModeLabel(xStatus?.auth_mode)}
                  </span>
                </span>
              ) : (
                <span className="inline-flex items-center gap-1.5 rounded-full border border-[#F59E0B]/35 bg-[#F59E0B]/12 px-2.5 py-0.5 text-[11.5px] font-medium text-[#F59E0B]">
                  <span className="h-1.5 w-1.5 rounded-full bg-[#F59E0B]" aria-hidden="true" />
                  <span>Live X API Not Connected</span>
                </span>
              )}

              {xStatus?.proxy_active && (
                <span
                  data-testid="x-proxy-badge"
                  title="HTTP/HTTPS proxy detected in Studio server environment"
                  className="inline-flex items-center gap-1 rounded-full border border-[#D4AF37]/30 bg-[#D4AF37]/10 px-2.5 py-0.5 text-[11px] font-medium text-[#E8C96D]"
                >
                  <Globe className="h-3 w-3 shrink-0" aria-hidden="true" />
                  <span>Proxy Active</span>
                </span>
              )}
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            aria-label="Close X connection dialog"
            data-testid="x-connect-close-btn"
            className="rounded-lg p-1.5 text-[var(--text-muted)] transition-colors hover:bg-[var(--surface-elevated)] hover:text-[var(--text-primary)] disabled:opacity-40"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-3.5 overflow-y-auto px-5 py-4">
          {/* Two Clean Auth Tabs */}
          <div
            role="tablist"
            aria-label="X authentication methods"
            className="grid grid-cols-2 gap-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-panel)] p-1"
          >
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'oauth2'}
              data-testid="x-tab-oauth2"
              onClick={() => setActiveTab('oauth2')}
              className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-[12.5px] font-medium transition-all ${
                activeTab === 'oauth2'
                  ? 'border border-[#D4AF37]/40 bg-[var(--surface-card)] text-[#E8C96D] shadow-sm'
                  : 'border border-transparent text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }`}
            >
              <Link2 className="h-3.5 w-3.5" />
              <span>OAuth 2.0 (1-Click)</span>
            </button>

            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'oauth1'}
              data-testid="x-tab-oauth1"
              onClick={() => setActiveTab('oauth1')}
              className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-[12.5px] font-medium transition-all ${
                activeTab === 'oauth1'
                  ? 'border border-[#D4AF37]/40 bg-[var(--surface-card)] text-[#E8C96D] shadow-sm'
                  : 'border border-transparent text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }`}
            >
              <KeyRound className="h-3.5 w-3.5" />
              <span>OAuth 1.0a Keys</span>
            </button>
          </div>

          {activeTab === 'oauth2' ? (
            <div data-testid="x-panel-oauth2" className="space-y-3.5">
              {/* Callback URL Presets + 1-Click Copy */}
              <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-panel)] p-3.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[11.5px] font-medium text-[var(--text-secondary)]">
                    OAuth 2.0 Callback URL
                  </span>
                  <button
                    type="button"
                    data-testid="x-copy-callback-btn"
                    onClick={() => void handleCopyCallback()}
                    className="inline-flex items-center gap-1 rounded-md border border-[var(--border-strong)] bg-[var(--surface-card)] px-2 py-0.5 text-[11px] font-medium text-[#E8C96D] transition-colors hover:border-[#D4AF37]/50 hover:bg-[#D4AF37]/12"
                  >
                    {copiedCallback ? (
                      <>
                        <Check className="h-3 w-3 text-[#34D399]" />
                        <span className="text-[#34D399]">Copied</span>
                      </>
                    ) : (
                      <>
                        <Copy className="h-3 w-3" />
                        <span>Copy</span>
                      </>
                    )}
                  </button>
                </div>

                {/* 1-Click Callback URL Presets */}
                <div
                  data-testid="x-callback-presets"
                  className="mt-2 flex flex-wrap gap-1.5"
                  role="group"
                  aria-label="Callback URL presets"
                >
                  {callbackPresets.map((presetUrl) => {
                    const preset = formatCallbackPreset(presetUrl);
                    const isSelected = callbackUrl === presetUrl;
                    return (
                      <button
                        key={presetUrl}
                        type="button"
                        data-testid={`x-callback-preset-${preset.slug}`}
                        aria-pressed={isSelected}
                        onClick={() => handleSelectPreset(presetUrl)}
                        className={`rounded-full border px-2.5 py-1 text-[11px] font-medium transition-all ${
                          isSelected
                            ? 'border-[#D4AF37]/65 bg-[#D4AF37]/18 text-[#E8C96D] shadow-sm'
                            : 'border-[var(--border-subtle)] bg-[#08080A] text-[var(--text-secondary)] hover:border-[#D4AF37]/35 hover:text-[var(--text-primary)]'
                        }`}
                      >
                        {preset.label}
                      </button>
                    );
                  })}
                </div>

                <code
                  data-testid="x-callback-url-display"
                  className="mt-2 block break-all rounded-lg border border-[var(--border-subtle)] bg-[#08080A] px-2.5 py-2 font-mono text-[11.5px] text-[var(--text-primary)]"
                >
                  {callbackUrl}
                </code>
              </div>

              {/* Compact OAuth Options Row */}
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-panel)] px-3.5 py-3">
                <label className="flex min-w-0 flex-1 cursor-pointer items-start gap-2.5">
                  <input
                    type="checkbox"
                    data-testid="x-media-scope-toggle"
                    checked={includeMediaScope}
                    onChange={(e) => setIncludeMediaScope(e.target.checked)}
                    className="mt-0.5 h-4 w-4 shrink-0 cursor-pointer rounded border border-[var(--border-strong)] bg-[#08080A] accent-[#D4AF37]"
                  />
                  <span className="min-w-0">
                    <span className="block text-[12px] font-medium text-[var(--text-primary)]">
                      Include <code className="font-mono text-[#E8C96D]">media.write</code> scope
                    </span>
                    <span className="block text-[10.5px] text-[var(--text-muted)]">
                      Uncheck if X rejects media.write on your app
                    </span>
                  </span>
                </label>

                <label className="flex shrink-0 items-center gap-2">
                  <span className="text-[11px] font-medium text-[var(--text-secondary)]">
                    Auth host
                  </span>
                  <select
                    data-testid="x-auth-host-select"
                    aria-label="X OAuth authorization domain"
                    value={authHost}
                    onChange={(e) => setAuthHost(e.target.value as XOAuthHost)}
                    className="rounded-lg border border-[var(--border-strong)] bg-[#08080A] px-2.5 py-1 font-mono text-[11.5px] text-[#E8C96D] transition-colors hover:border-[#D4AF37]/45 focus:border-[#D4AF37]/65 focus:outline-none"
                  >
                    <option value="x.com">x.com</option>
                    <option value="twitter.com">twitter.com</option>
                  </select>
                </label>
              </div>

              {/* Required Scopes */}
              <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-panel)] p-3.5">
                <span className="block text-[11.5px] font-medium text-[var(--text-secondary)]">
                  Required X Scopes
                </span>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {REQUIRED_OAUTH2_SCOPES.map((scope) => {
                    const excluded = scope === 'media.write' && !includeMediaScope;
                    return (
                      <span
                        key={scope}
                        title={excluded ? 'Excluded from authorization request' : undefined}
                        className={`rounded-full border px-2.5 py-0.5 font-mono text-[11px] transition-opacity ${
                          excluded
                            ? 'border-[var(--border-subtle)] bg-[#08080A] text-[var(--text-muted)] line-through opacity-55'
                            : 'border-[#D4AF37]/25 bg-[#08080A] text-[#E8C96D]'
                        }`}
                      >
                        {scope}
                      </span>
                    );
                  })}
                </div>
              </div>

              {/* OAuth 2.0 Connect CTA OR Concise .env Setup Snippet */}
              {xStatus?.oauth2_client_configured ? (
                <div className="rounded-xl border border-[#D4AF37]/30 bg-[#D4AF37]/8 p-4">
                  <p className="text-[12.5px] leading-relaxed text-[var(--text-primary)]">
                    OAuth 2.0 client is configured. Authorize with your X account to enable 1-click
                    live thread and media publishing.
                  </p>
                  <button
                    type="button"
                    data-testid="x-oauth-start-btn"
                    disabled={startingOAuth || completingCallback}
                    onClick={() => void handleStartOAuthClick()}
                    className="mt-3 inline-flex w-full items-center justify-center gap-2 rounded-full bg-[#D4AF37] px-4 py-2.5 text-[13px] font-semibold text-[#09090B] transition-colors hover:bg-[#E5C458] disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {startingOAuth ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" />
                        <span>Redirecting to {authHost}…</span>
                      </>
                    ) : (
                      <>
                        <ExternalLink className="h-3.5 w-3.5" />
                        <span>{isOAuth2Connected ? 'Reconnect with X' : 'Connect with X'}</span>
                      </>
                    )}
                  </button>
                </div>
              ) : (
                <div
                  data-testid="x-oauth2-setup-snippet"
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-panel)] p-3.5"
                >
                  <p className="text-[12px] font-medium text-[var(--text-primary)]">
                    Configure OAuth 2.0 in <code className="font-mono text-[#E8C96D]">.env</code>
                  </p>
                  <p className="mt-1 text-[11.5px] leading-relaxed text-[var(--text-secondary)]">
                    Add your X Developer Portal OAuth 2.0 Client ID (and Client Secret for
                    confidential web apps), register the Callback URL above, and restart Studio:
                  </p>
                  <pre className="mt-2.5 overflow-x-auto rounded-lg border border-[var(--border-subtle)] bg-[#08080A] p-2.5 font-mono text-[11px] leading-relaxed text-[#E8C96D]">
                    {'PRED17_X_OAUTH2_CLIENT_ID=<your-client-id>\n'}
                    {'# Optional for confidential web apps:\n'}
                    {'PRED17_X_OAUTH2_CLIENT_SECRET'}
                    {'=<your-client-secret>'}
                  </pre>
                </div>
              )}

              {/* Collapsible Troubleshooting & Manual Callback Completion Panel */}
              <div className="overflow-hidden rounded-xl border border-[#D4AF37]/25 bg-[var(--surface-panel)]">
                <button
                  type="button"
                  data-testid="x-troubleshoot-toggle"
                  aria-expanded={troubleshootOpen}
                  onClick={() => setTroubleshootOpen((v) => !v)}
                  className="flex w-full items-center justify-between gap-2 px-3.5 py-2.5 text-left text-[12px] font-medium text-[#E8C96D] transition-colors hover:bg-[var(--surface-elevated)]/60"
                >
                  <span className="inline-flex items-center gap-2">
                    <HelpCircle className="h-3.5 w-3.5 shrink-0 text-[#D4AF37]" />
                    <span>Fix &apos;Something went wrong&apos; on X</span>
                  </span>
                  <ChevronDown
                    className={`h-3.5 w-3.5 shrink-0 text-[var(--text-muted)] transition-transform ${
                      troubleshootOpen ? 'rotate-180 text-[#E8C96D]' : ''
                    }`}
                  />
                </button>

                {troubleshootOpen && (
                  <div
                    data-testid="x-troubleshoot-panel"
                    className="space-y-3 border-t border-[var(--border-subtle)] bg-[#08080A]/65 px-3.5 py-3"
                  >
                    <ol className="list-decimal space-y-2 pl-4 text-[11.5px] leading-relaxed text-[var(--text-secondary)]">
                      <li>
                        Register{' '}
                        <code className="font-mono text-[#E8C96D]">
                          http://lvh.me:8000/api/x/oauth/callback
                        </code>{' '}
                        (resolves to <code className="font-mono text-[var(--text-primary)]">127.0.0.1</code>{' '}
                        automatically — fixes X rejecting{' '}
                        <code className="font-mono text-[var(--text-primary)]">localhost</code>!) and
                        make sure Callback URI matches character-for-character with zero trailing
                        slash.
                      </li>
                      <li>
                        In Developer Portal →{' '}
                        <strong className="font-medium text-[var(--text-primary)]">
                          User authentication settings
                        </strong>
                        : set{' '}
                        <strong className="font-medium text-[var(--text-primary)]">
                          App permissions = Read and write
                        </strong>
                        ,{' '}
                        <strong className="font-medium text-[var(--text-primary)]">
                          Type of App = Web App, Automated App or Bot
                        </strong>
                        , and ensure App is inside a{' '}
                        <strong className="font-medium text-[var(--text-primary)]">Project</strong>{' '}
                        (not Standalone).
                      </li>
                      <li>
                        Make sure you are signed into{' '}
                        <code className="font-mono text-[var(--text-primary)]">x.com</code> in the
                        same browser window, or try unchecking{' '}
                        <code className="font-mono text-[#E8C96D]">media.write</code> above / pasting
                        the redirected callback URL below if a browser proxy intercepted localhost.
                      </li>
                    </ol>

                    <form
                      onSubmit={(e) => void handleCompleteCallbackSubmit(e)}
                      className="space-y-2 border-t border-[var(--border-subtle)] pt-3"
                    >
                      <label
                        htmlFor="x-manual-callback-input"
                        className="block text-[11px] font-medium text-[var(--text-secondary)]"
                      >
                        Paste redirected callback URL to complete OAuth manually
                      </label>
                      <div className="flex flex-col gap-2 sm:flex-row">
                        <input
                          id="x-manual-callback-input"
                          type="text"
                          data-testid="x-manual-callback-input"
                          value={manualCallbackUrl}
                          onChange={(e) => setManualCallbackUrl(e.target.value)}
                          placeholder="http://lvh.me:8000/api/x/oauth/callback?state=...&code=..."
                          className="min-w-0 flex-1 rounded-lg border border-[var(--border-strong)] bg-[#08080A] px-2.5 py-1.5 font-mono text-[11.5px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[#D4AF37]/60 focus:outline-none"
                        />
                        <button
                          type="submit"
                          data-testid="x-manual-callback-submit"
                          disabled={completingCallback || !manualCallbackUrl.trim()}
                          className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-lg border border-[#D4AF37]/45 bg-[#D4AF37]/15 px-3 py-1.5 text-[11.5px] font-semibold text-[#E8C96D] transition-colors hover:border-[#D4AF37]/75 hover:bg-[#D4AF37]/25 disabled:cursor-not-allowed disabled:opacity-45"
                        >
                          {completingCallback ? (
                            <>
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                              <span>Completing…</span>
                            </>
                          ) : (
                            <span>Complete OAuth</span>
                          )}
                        </button>
                      </div>
                    </form>
                  </div>
                )}
              </div>
            </div>
          ) : (
            <div data-testid="x-panel-oauth1" className="space-y-3.5">
              <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-panel)] p-3.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[12px] font-medium text-[var(--text-primary)]">
                    OAuth 1.0a Environment Checklist
                  </span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10.5px] font-semibold ${
                      xStatus?.oauth1_configured
                        ? 'border border-[#34D399]/35 bg-[#34D399]/12 text-[#34D399]'
                        : 'border border-[#F59E0B]/35 bg-[#F59E0B]/12 text-[#F59E0B]'
                    }`}
                  >
                    {xStatus?.oauth1_configured ? 'All 4 keys set' : 'Setup required'}
                  </span>
                </div>
                <p className="mt-1 text-[11.5px] leading-relaxed text-[var(--text-secondary)]">
                  Set all four Read &amp; Write keys from X Developer Portal in{' '}
                  <code className="font-mono text-[#E8C96D]">.env</code> for direct OAuth 1.0a
                  signing:
                </p>

                <ul className="mt-3 space-y-1.5" role="list">
                  {OAUTH1_ENV_VARS.map((item) => {
                    const isSet = isOAuth1VarSet(item.key);
                    return (
                      <li
                        key={item.key}
                        className="flex items-center justify-between gap-2 rounded-lg border border-[var(--border-subtle)] bg-[#08080A] px-3 py-2"
                      >
                        <div className="min-w-0">
                          <code className="block truncate font-mono text-[11.5px] text-[var(--text-primary)]">
                            {item.key}
                          </code>
                          <span className="text-[10.5px] text-[var(--text-muted)]">
                            {item.label}
                          </span>
                        </div>
                        <span
                          className={`shrink-0 rounded-full px-2 py-0.5 text-[10.5px] font-medium ${
                            isSet
                              ? 'border border-[#34D399]/30 bg-[#34D399]/12 text-[#34D399]'
                              : 'border border-[#F59E0B]/30 bg-[#F59E0B]/12 text-[#F59E0B]'
                          }`}
                        >
                          {isSet ? 'Configured' : 'Missing'}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              </div>
            </div>
          )}

          {/* Inline Verify / Action Result */}
          {verifyResult && (
            <div
              data-testid="x-verify-result"
              role="status"
              className={`rounded-xl border px-3.5 py-2.5 text-[12px] ${
                verifyResult.ok
                  ? 'border-[#34D399]/35 bg-[#34D399]/12 text-[#34D399]'
                  : 'border-[#FB7185]/35 bg-[#FB7185]/12 text-[#FDA4AF]'
              }`}
            >
              <div className="flex items-start gap-2">
                {verifyResult.ok ? (
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[#34D399]" />
                ) : (
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[#FB7185]" />
                )}
                <div className="min-w-0">
                  {verifyResult.ok ? (
                    <p className="font-medium">
                      {verifiedHandle ? `${verifiedHandle} verified!` : 'X connection verified!'}{' '}
                      <span className="opacity-80">
                        ({formatAuthModeLabel(verifyResult.auth_mode)})
                      </span>
                    </p>
                  ) : (
                    <p className="leading-snug">
                      {verifyResult.error ||
                        'Could not verify X credentials. Check your .env keys or connect with OAuth 2.0.'}
                    </p>
                  )}
                </div>
              </div>
            </div>
          )}

          {actionError && (
            <div
              role="alert"
              className="rounded-xl border border-[#FB7185]/35 bg-[#FB7185]/12 px-3.5 py-2.5 text-[12px] text-[#FDA4AF]"
            >
              {actionError}
            </div>
          )}

          <p className="text-[11px] leading-relaxed text-[var(--text-muted)]">
            Zero-API fallback: even without X API keys, you can use{' '}
            <span className="text-[var(--text-secondary)]">Open in X</span> and{' '}
            <span className="text-[var(--text-secondary)]">Copy Thread</span> in the publish panel
            to post manually at $0 API cost.
          </p>
        </div>

        {/* Action Footer */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-subtle)] bg-[var(--surface-panel)] px-5 py-3.5">
          <div className="flex items-center gap-2">
            <button
              type="button"
              data-testid="x-verify-btn"
              disabled={verifying || busy}
              onClick={() => void handleVerifyClick()}
              className="inline-flex items-center gap-1.5 rounded-full border border-[#D4AF37]/40 bg-[#D4AF37]/12 px-3.5 py-1.5 text-[12px] font-semibold text-[#E8C96D] transition-colors hover:border-[#D4AF37]/70 hover:bg-[#D4AF37]/20 disabled:cursor-not-allowed disabled:opacity-45"
            >
              {verifying ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  <span>Testing…</span>
                </>
              ) : (
                <>
                  <ShieldCheck className="h-3.5 w-3.5" />
                  <span>Test Connection</span>
                </>
              )}
            </button>

            {isOAuth2Connected && (
              <button
                type="button"
                data-testid="x-disconnect-btn"
                disabled={busy || verifying}
                onClick={() => void handleDisconnectClick()}
                className="inline-flex items-center gap-1.5 rounded-full border border-[#FB7185]/35 bg-transparent px-3 py-1.5 text-[12px] font-medium text-[#FB7185] transition-colors hover:border-[#FB7185]/65 hover:bg-[#FB7185]/12 disabled:cursor-not-allowed disabled:opacity-45"
              >
                {disconnecting ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <LogOut className="h-3.5 w-3.5" />
                )}
                <span>Disconnect</span>
              </button>
            )}
          </div>

          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            className="rounded-full border border-[var(--border-strong)] px-3.5 py-1.5 text-[12px] font-medium text-[var(--text-primary)] transition-colors hover:bg-[var(--surface-elevated)] disabled:opacity-45"
          >
            Done
          </button>
        </div>
      </div>
    </div>
  );
}
