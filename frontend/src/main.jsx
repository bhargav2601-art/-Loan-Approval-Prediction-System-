import React, { useEffect, useMemo, useState } from 'react';
import { createRoot } from 'react-dom/client';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Award,
  BadgeCheck,
  BarChart3,
  Bot,
  Briefcase,
  Building2,
  Calendar,
  Camera,
  CheckCircle2,
  ChevronRight,
  CircleDollarSign,
  Clock3,
  Edit3,
  Eye,
  EyeOff,
  GraduationCap,
  Heart,
  HelpCircle,
  Info,
  KeyRound,
  Landmark,
  LockKeyhole,
  LogOut,
  Mail,
  Menu,
  MessageCircle,
  PieChart,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  Table2,
  Target,
  ThumbsUp,
  Trash2,
  TrendingUp,
  UserPlus,
  UserRound,
  Users,
  Wallet,
  X,
  XCircle,
} from 'lucide-react';
import {
  ArcElement,
  BarElement,
  CategoryScale,
  Chart as ChartJS,
  Legend,
  LinearScale,
  Tooltip,
} from 'chart.js';
import { Bar, Doughnut } from 'react-chartjs-2';
import { API_BASE, api, setUnauthorizedHandler } from './apiClient';
import { ErrorBoundary } from './ErrorBoundary';
import './styles.css';

ChartJS.register(ArcElement, BarElement, CategoryScale, LinearScale, Tooltip, Legend);

function resolveAssetUrl(path) {
  if (!path) return '';
  if (/^https?:\/\//.test(path)) return path;
  if (!API_BASE) return path;
  return `${API_BASE}${path}`;
}

function currency(value) {
  return new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(value || 0);
}

function formatPercent(value) {
  return `${Number(value || 0).toFixed(1)}%`;
}

function routeToView(pathname) {
  const params = new URLSearchParams(window.location.search);
  if (params.get('reset_token')) return 'reset-password';
  if (pathname === '/model-insights') return 'model-insights';
  if (pathname === '/register') return 'register';
  if (pathname === '/login') return 'login';
  if (pathname === '/forgot-password') return 'forgot-password';
  if (pathname === '/reset-password') return 'reset-password';
  return 'landing';
}

function viewToRoute(view) {
  if (view === 'model-insights') return '/model-insights';
  if (view === 'register') return '/register';
  if (view === 'login') return '/login';
  if (view === 'forgot-password') return '/forgot-password';
  if (view === 'reset-password') return '/reset-password';
  return '/';
}

function App() {
  const initialParams = useMemo(() => new URLSearchParams(window.location.search), []);
  const [user, setUser] = useState(null);
  const [view, setView] = useState(() => routeToView(window.location.pathname));
  const [authNotice, setAuthNotice] = useState('');
  const [prefillEmail, setPrefillEmail] = useState('');
  const [resetTokenFromUrl] = useState(() => initialParams.get('reset_token') || '');
  const [emailVerifyToken] = useState(() => initialParams.get('email_verify_token') || '');
  const [history, setHistory] = useState({ loans: [], stats: { total: 0, approved: 0, risky: 0, rejected: 0 } });
  const [latestResult, setLatestResult] = useState(null);
  const [latestFormData, setLatestFormData] = useState(null);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [formResetToken, setFormResetToken] = useState(0);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null);
      setView('login');
    });
    return () => setUnauthorizedHandler(null);
  }, []);

  useEffect(() => {
    api('/api/me')
      .then((data) => {
        if (data.user) {
          setUser(data.user);
          if (initialParams.get('email_verify_token')) {
            setView('profile');
          } else if (window.location.pathname === '/model-insights' && data.user.role === 'admin') {
            setView('model-insights');
          } else {
            setView(data.user.role === 'admin' ? 'admin' : 'dashboard');
          }
        }
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    const onPopState = () => setView(routeToView(window.location.pathname));
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);

  useEffect(() => {
    const nextPath = viewToRoute(view);
    if (window.location.pathname !== nextPath && !window.location.search) {
      window.history.replaceState({}, '', nextPath);
    }
  }, [view]);

  async function refreshHistory() {
    if (!user || user.role !== 'user') return;
    const data = await api('/api/history');
    setHistory(data);
  }

  useEffect(() => {
    refreshHistory().catch(() => {});
  }, [user]);

  async function logout() {
    await api('/api/logout', { method: 'POST', body: '{}' });
    setUser(null);
    setAuthNotice('You have been signed out.');
    setHistory({ loans: [], stats: { total: 0, approved: 0, risky: 0, rejected: 0 } });
    setLatestResult(null);
    setLatestFormData(null);
    setView('login');
  }

  function startNewApplication() {
    setLatestResult(null);
    setLatestFormData(null);
    setFormResetToken((current) => current + 1);
    setView('apply');
  }

  useEffect(() => {
    if (!mobileOpen) return undefined;
    const onKeyDown = (event) => {
      if (event.key === 'Escape') setMobileOpen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [mobileOpen]);

  const navItems = user
    ? [
        ['dashboard', user.role === 'user' ? 'Dashboard' : null],
        ['apply', user.role === 'user' ? 'Apply' : null],
        ['profile', 'Profile'],
        ['admin', user.role === 'admin' ? 'Admin' : null],
        ['model-insights', user.role === 'admin' ? 'Model Insights' : null],
      ].filter((item) => item[1])
    : [];

  return (
    <div className="app-shell">
      <header className="topbar">
        <button className="brand" onClick={() => setView(user ? (user.role === 'admin' ? 'admin' : 'dashboard') : 'landing')}>
          <span className="brand-mark"><Landmark size={20} /></span>
          <span>SmartLoan AI</span>
        </button>
        <nav className="nav-links">
          {navItems.map(([key, label]) => (
            <button key={key} className={view === key ? 'active' : ''} onClick={() => setView(key)}>
              {label}
            </button>
          ))}
        </nav>
        <div className="top-actions">
          {user ? (
            <>
              <span className="user-pill"><UserRound size={16} /> {user.full_name || user.name}</span>
              <button className="icon-btn" onClick={logout} aria-label="Logout"><LogOut size={18} /></button>
            </>
          ) : (
            <>
              <button className="ghost-btn" onClick={() => { setAuthNotice(''); setView('register'); }}>Create Account</button>
              <button className="primary-btn compact" onClick={() => { setAuthNotice(''); setView('login'); }}>Sign In</button>
            </>
          )}
          <button
            className="icon-btn menu-btn"
            onClick={() => setMobileOpen(true)}
            aria-label="Menu"
            aria-expanded={mobileOpen}
          >
            <Menu />
          </button>
        </div>
      </header>

      {mobileOpen && (
        <div
          className="mobile-menu-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Navigation menu"
          onClick={(event) => {
            if (event.target === event.currentTarget) setMobileOpen(false);
          }}
        >
          <div className="mobile-menu">
            <div className="mobile-menu-head">
              <span className="brand-inline"><Landmark size={18} /> SmartLoan AI</span>
              <button className="icon-btn close-menu" onClick={() => setMobileOpen(false)} aria-label="Close menu"><X /></button>
            </div>
            {user && (
              <div className="mobile-user-card">
                <UserRound size={16} />
                <div>
                  <strong>{user.full_name || user.name}</strong>
                  <span>{user.email}</span>
                </div>
              </div>
            )}
            <div className="mobile-menu-links">
              {(user ? navItems : [['landing', 'Home'], ['login', 'Sign In'], ['register', 'Create Account']]).map(([key, label]) => (
                <button
                  key={key}
                  className={view === key ? 'active' : ''}
                  onClick={() => {
                    setAuthNotice('');
                    setView(key);
                    setMobileOpen(false);
                  }}
                >
                  {label}
                </button>
              ))}
            </div>
            {user && (
              <button
                className="secondary-btn mobile-logout-btn"
                onClick={() => {
                  setMobileOpen(false);
                  logout();
                }}
              >
                <LogOut size={16} /> Sign Out
              </button>
            )}
          </div>
        </div>
      )}

      <main>
        {view === 'landing' && <Landing onStart={() => setView('login')} onRegister={() => setView('register')} />}
        {view === 'login' && (
          <Login
            initialEmail={prefillEmail}
            notice={authNotice}
            onAuthed={(nextUser) => {
              setAuthNotice('');
              setUser(nextUser);
              setView(nextUser.role === 'admin' ? 'admin' : 'dashboard');
            }}
            onCreateAccount={() => { setAuthNotice(''); setView('register'); }}
            onForgotPassword={() => { setAuthNotice(''); setView('forgot-password'); }}
          />
        )}
        {view === 'register' && (
          <Register
            onRegistered={(registeredEmail, msg) => {
              setPrefillEmail(registeredEmail);
              setAuthNotice(msg || 'Account created successfully. Please sign in.');
              setView('login');
            }}
            onSignIn={() => { setAuthNotice(''); setView('login'); }}
          />
        )}
        {view === 'forgot-password' && (
          <ForgotPassword
            onBackToLogin={() => setView('login')}
            onEnterResetToken={() => setView('reset-password')}
          />
        )}
        {view === 'reset-password' && (
          <ResetPassword
            initialToken={resetTokenFromUrl}
            onResetSuccess={(msg) => {
              setAuthNotice(msg || 'Password reset successfully. Please sign in.');
              setView('login');
            }}
            onBackToLogin={() => setView('login')}
          />
        )}
        {view === 'dashboard' && user?.role === 'user' && (
          <Dashboard
            user={user}
            history={history}
            onApply={startNewApplication}
            onRefresh={refreshHistory}
            onViewLoan={async (loanId) => {
              const data = await api(`/api/loans/${loanId}`);
              setLatestResult(data.loan);
              setView('result');
            }}
          />
        )}
        {view === 'apply' && user?.role === 'user' && <LoanForm resetToken={formResetToken} onResult={(result, formData) => { setLatestResult(result); setLatestFormData(formData); refreshHistory(); setView('result'); }} />}
        {view === 'result' && user?.role === 'user' && <Result result={latestResult || history.loans[0]} onApply={startNewApplication} onBack={() => setView('dashboard')} />}
        {view === 'profile' && user && (
          <Profile
            user={user}
            onUserUpdated={setUser}
            onLogout={logout}
            onForgotPassword={() => setView('forgot-password')}
            onResetPassword={() => setView('reset-password')}
            initialEmailVerifyToken={emailVerifyToken}
          />
        )}
        {view === 'admin' && user?.role === 'admin' && <Admin currentUser={user} />}
        {view === 'model-insights' && user?.role === 'admin' && <ModelInsights />}
        {user && ((['dashboard', 'apply', 'result'].includes(view) && user.role !== 'user') || (['admin', 'model-insights'].includes(view) && user.role !== 'admin')) && <AccessDenied user={user} />}
      </main>

      {user?.role === 'user' && <Chatbot />}
    </div>
  );
}

function Landing({ onStart, onRegister }) {
  const features = [
    [Activity, 'Credit scoring', 'Instant approval assessment powered by a trained underwriting model.'],
    [ShieldCheck, 'Explainable factors', 'Clear financial reasons and actionable next steps for every case.'],
    [TrendingUp, 'Risk index', 'A 0 to 100 risk score calibrated against repayment capacity.'],
    [Bot, 'Application assistant', 'Interactive guidance on DTI, EMI impact, and eligibility drivers.'],
  ];

  return (
    <section className="landing">
      <div className="hero-copy">
        <span className="eyebrow"><BadgeCheck size={15} /> Automated Credit Underwriting</span>
        <h1>Clearer loan decisions, backed by real math.</h1>
        <p>Evaluate borrower affordability, credit quality, and policy rules in seconds—with transparent explanations for every approved, manual, or declined application.</p>
        <div className="hero-actions">
          <button className="primary-btn" onClick={onStart}>Sign In <ArrowRight size={17} /></button>
          <button className="secondary-btn" onClick={onRegister}>Create Account</button>
        </div>
      </div>
      <div className="hero-panel">
        <div className="approval-card">
          <div>
            <span className="muted">Approval probability</span>
            <strong className="num">82.0%</strong>
          </div>
          <span className="status approved">Approved</span>
        </div>
        <div className="risk-meter">
          <div className="risk-meter-meta">
            <span>Composite Risk Score</span>
            <strong>Low Risk Profile</strong>
            <small>DTI 21.7% &middot; Verified salaried income</small>
          </div>
          <RiskMeter score={18} />
        </div>
        <div className="mini-ledger">
          {['Verified income consistency', 'Healthy credit history (780)', 'Manageable existing obligations'].map((item) => (
            <div key={item}><CheckCircle2 size={16} /> {item}</div>
          ))}
        </div>
      </div>
      <div className="feature-grid">
        {features.map(([Icon, title, text]) => (
          <article className="feature-card" key={title}>
            <div className="feature-icon"><Icon size={18} /></div>
            <h3>{title}</h3>
            <p>{text}</p>
          </article>
        ))}
      </div>
    </section>
  );
}

function PasswordInput({ value, onChange, placeholder = 'Enter password', autoComplete = 'current-password', id }) {
  const [visible, setVisible] = useState(false);
  return (
    <div className="input-icon input-password">
      <LockKeyhole size={18} />
      <input
        id={id}
        type={visible ? 'text' : 'password'}
        value={value}
        onChange={onChange}
        placeholder={placeholder}
        autoComplete={autoComplete}
        required
      />
      <button
        type="button"
        className="password-toggle"
        onClick={() => setVisible((v) => !v)}
        aria-label={visible ? 'Hide password' : 'Show password'}
      >
        {visible ? <EyeOff size={17} /> : <Eye size={17} />}
      </button>
    </div>
  );
}

function Login({ initialEmail = '', notice = '', onAuthed, onCreateAccount, onForgotPassword }) {
  const [email, setEmail] = useState(initialEmail);
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (initialEmail) setEmail(initialEmail);
  }, [initialEmail]);

  async function submit(event) {
    event.preventDefault();
    setError('');
    if (!email.trim() || !password) {
      setError('Enter both your email address and password.');
      return;
    }
    setLoading(true);
    try {
      const data = await api('/api/login', {
        method: 'POST',
        body: JSON.stringify({ email: email.trim(), password }),
      });
      onAuthed(data.user);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="auth-wrap">
      <div className="auth-card">
        <span className="eyebrow"><LockKeyhole size={16} /> Secure sign in</span>
        <h2>Sign in to SmartLoan AI</h2>
        <p>Use your registered email and password. Your account workspace loads automatically.</p>

        {notice && <div className="success-banner"><CheckCircle2 size={16} /> <span>{notice}</span></div>}

        <form onSubmit={submit}>
          <label htmlFor="login-email">Email address</label>
          <div className="input-icon">
            <Mail size={18} />
            <input
              id="login-email"
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="name@example.com"
              autoComplete="email"
              required
            />
          </div>

          <div className="label-row">
            <label htmlFor="login-password">Password</label>
            <button type="button" className="text-link" onClick={onForgotPassword}>Forgot Password?</button>
          </div>
          <PasswordInput
            id="login-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            placeholder="Enter your password"
            autoComplete="current-password"
          />

          {error && <div className="error"><XCircle size={16} /> {error}</div>}
          <button className="primary-btn full" type="submit" disabled={loading}>
            {loading ? <span className="spinner" /> : 'Sign In'}
          </button>
        </form>

        <div className="auth-footer">
          <span>New to SmartLoan AI?</span>
          <button type="button" className="text-link" onClick={onCreateAccount}>Create Account</button>
        </div>
      </div>
    </section>
  );
}

function Register({ onRegistered, onSignIn }) {
  const [form, setForm] = useState({
    full_name: '',
    email: '',
    password: '',
    confirm_password: '',
  });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  function update(key, value) {
    setForm((current) => ({ ...current, [key]: value }));
  }

  async function submit(event) {
    event.preventDefault();
    setError('');
    if (!form.full_name.trim() || !form.email.trim() || !form.password || !form.confirm_password) {
      setError('All registration fields are required.');
      return;
    }
    if (form.password !== form.confirm_password) {
      setError('Passwords do not match.');
      return;
    }
    setLoading(true);
    try {
      const data = await api('/api/register', {
        method: 'POST',
        body: JSON.stringify({
          full_name: form.full_name.trim(),
          email: form.email.trim(),
          password: form.password,
          confirm_password: form.confirm_password,
        }),
      });
      onRegistered(data.user?.email || form.email.trim(), data.message);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="auth-wrap">
      <div className="auth-card">
        <span className="eyebrow"><UserPlus size={16} /> Member registration</span>
        <h2>Create your account</h2>
        <p>Register as a SmartLoan AI member to evaluate loans and manage your profile.</p>

        <form onSubmit={submit}>
          <label htmlFor="reg-name">Full Name</label>
          <div className="input-icon">
            <UserPlus size={18} />
            <input
              id="reg-name"
              type="text"
              value={form.full_name}
              onChange={(event) => update('full_name', event.target.value)}
              placeholder="Enter your full name"
              autoComplete="name"
              required
            />
          </div>

          <label htmlFor="reg-email">Email Address</label>
          <div className="input-icon">
            <Mail size={18} />
            <input
              id="reg-email"
              type="email"
              value={form.email}
              onChange={(event) => update('email', event.target.value)}
              placeholder="name@example.com"
              autoComplete="email"
              required
            />
          </div>

          <label htmlFor="reg-password">Password</label>
          <PasswordInput
            id="reg-password"
            value={form.password}
            onChange={(event) => update('password', event.target.value)}
            placeholder="Min 8 chars, upper, lower, number, symbol"
            autoComplete="new-password"
          />

          <label htmlFor="reg-confirm">Confirm Password</label>
          <PasswordInput
            id="reg-confirm"
            value={form.confirm_password}
            onChange={(event) => update('confirm_password', event.target.value)}
            placeholder="Re-enter your password"
            autoComplete="new-password"
          />

          {error && <div className="error"><XCircle size={16} /> {error}</div>}
          <button className="primary-btn full" type="submit" disabled={loading}>
            {loading ? <span className="spinner" /> : 'Create Account'}
          </button>
        </form>

        <div className="auth-footer">
          <span>Already have an account?</span>
          <button type="button" className="text-link" onClick={onSignIn}>Sign In</button>
        </div>
      </div>
    </section>
  );
}

function ForgotPassword({ onBackToLogin, onEnterResetToken }) {
  const [email, setEmail] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [status, setStatus] = useState(null);

  async function submit(event) {
    event.preventDefault();
    setError('');
    setStatus(null);
    setLoading(true);
    try {
      const data = await api('/api/forgot-password', {
        method: 'POST',
        body: JSON.stringify({ email: email.trim() }),
      });
      setStatus(data);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="auth-wrap">
      <div className="auth-card">
        <span className="eyebrow"><KeyRound size={16} /> Account recovery</span>
        <h2>Reset your password</h2>
        <p>Enter your registered email address to request a single-use password reset link.</p>

        <form onSubmit={submit}>
          <label htmlFor="forgot-email">Registered Email Address</label>
          <div className="input-icon">
            <Mail size={18} />
            <input
              id="forgot-email"
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="name@example.com"
              autoComplete="email"
              required
            />
          </div>

          {error && <div className="error"><XCircle size={16} /> {error}</div>}
          {status && (
            <div className={status.email_delivery_configured ? 'success-banner' : 'warning-banner'}>
              <span>{status.message}</span>
            </div>
          )}

          <button className="primary-btn full" type="submit" disabled={loading}>
            {loading ? <span className="spinner" /> : 'Request Reset Link'}
          </button>
        </form>

        <div className="auth-footer">
          <button type="button" className="text-link" onClick={onEnterResetToken}>Have a reset token?</button>
          <button type="button" className="text-link" onClick={onBackToLogin}>Back to Sign In</button>
        </div>
      </div>
    </section>
  );
}

function ResetPassword({ initialToken = '', onResetSuccess, onBackToLogin }) {
  const [token, setToken] = useState(initialToken);
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  async function submit(event) {
    event.preventDefault();
    setError('');
    if (newPassword !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }
    setLoading(true);
    try {
      const data = await api('/api/reset-password', {
        method: 'POST',
        body: JSON.stringify({
          token: token.trim(),
          new_password: newPassword,
          confirm_password: confirmPassword,
        }),
      });
      if (window.location.search) {
        window.history.replaceState({}, '', '/login');
      }
      onResetSuccess(data.message);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="auth-wrap">
      <div className="auth-card">
        <span className="eyebrow"><KeyRound size={16} /> Password reset</span>
        <h2>Choose a new password</h2>
        <p>Enter your reset token and choose a strong new password.</p>

        <form onSubmit={submit}>
          <label htmlFor="reset-token">Reset Token</label>
          <div className="input-icon">
            <KeyRound size={18} />
            <input
              id="reset-token"
              type="text"
              value={token}
              onChange={(event) => setToken(event.target.value)}
              placeholder="Paste single-use reset token"
              required
            />
          </div>

          <label htmlFor="reset-new-pw">New Password</label>
          <PasswordInput
            id="reset-new-pw"
            value={newPassword}
            onChange={(event) => setNewPassword(event.target.value)}
            placeholder="Min 8 chars, upper, lower, number, symbol"
            autoComplete="new-password"
          />

          <label htmlFor="reset-confirm-pw">Confirm New Password</label>
          <PasswordInput
            id="reset-confirm-pw"
            value={confirmPassword}
            onChange={(event) => updateConfirm(event)}
            placeholder="Re-enter new password"
            autoComplete="new-password"
          />

          {error && <div className="error"><XCircle size={16} /> {error}</div>}
          <button className="primary-btn full" type="submit" disabled={loading}>
            {loading ? <span className="spinner" /> : 'Update Password'}
          </button>
        </form>

        <div className="auth-footer">
          <button type="button" className="text-link" onClick={onBackToLogin}>Back to Sign In</button>
        </div>
      </div>
    </section>
  );

  function updateConfirm(event) {
    setConfirmPassword(event.target.value);
  }
}
function Dashboard({ user, history, onApply, onRefresh, onViewLoan }) {
  const stats = history.stats;
  const approvalRate = stats.total > 0 ? Math.round((stats.approved / stats.total) * 100) : 0;
  const [statusFilter, setStatusFilter] = useState('');
  const [sortBy, setSortBy] = useState('newest');
  const [filteredLoans, setFilteredLoans] = useState(null);
  const [actionMsg, setActionMsg] = useState('');
  const [actionError, setActionError] = useState('');
  const [lastArchivedId, setLastArchivedId] = useState(null);
  const [editingLoan, setEditingLoan] = useState(null);
  const [editForm, setEditForm] = useState({ loan_amount: '', loan_tenure_months: '', existing_loans: '', review_notes: '' });
  const [savingEdit, setSavingEdit] = useState(false);

  useEffect(() => {
    let active = true;
    if (!statusFilter && sortBy === 'newest') {
      setFilteredLoans(null);
      return undefined;
    }
    const params = new URLSearchParams({ sort: sortBy });
    if (statusFilter) params.set('status', statusFilter);
    api(`/api/history?${params.toString()}`)
      .then((data) => {
        if (active) setFilteredLoans(data.loans || []);
      })
      .catch((err) => {
        if (active) setActionError(err.message);
      });
    return () => {
      active = false;
    };
  }, [statusFilter, sortBy, history]);

  function openEditModal(loan) {
    setActionError('');
    setActionMsg('');
    setEditingLoan(loan);
    setEditForm({
      loan_amount: String(loan.loan_amount ?? ''),
      loan_tenure_months: String(loan.loan_tenure ?? ''),
      existing_loans: String(loan.existing_loans ?? '0'),
      review_notes: loan.review_notes || '',
    });
  }

  async function submitEdit(event) {
    event.preventDefault();
    if (!editingLoan) return;
    setSavingEdit(true);
    setActionError('');
    try {
      await api(`/api/loans/${editingLoan.id}`, {
        method: 'PATCH',
        body: JSON.stringify({
          loan_amount: Number(editForm.loan_amount),
          loan_tenure_months: Number(editForm.loan_tenure_months),
          existing_loans: Number(editForm.existing_loans || 0),
          review_notes: editForm.review_notes,
        }),
      });
      setEditingLoan(null);
      setActionMsg('Loan application updated and re-scored.');
      if (onRefresh) await onRefresh();
    } catch (err) {
      setActionError(err.message);
    } finally {
      setSavingEdit(false);
    }
  }

  async function archiveLoan(loanId) {
    setActionError('');
    setActionMsg('');
    try {
      await api(`/api/loans/${loanId}`, { method: 'DELETE' });
      setLastArchivedId(loanId);
      setActionMsg('Loan moved to archive.');
      if (onRefresh) await onRefresh();
    } catch (err) {
      setActionError(err.message);
    }
  }

  async function restoreLoan(loanId) {
    setActionError('');
    try {
      await api(`/api/loans/${loanId}/restore`, { method: 'PATCH', body: '{}' });
      setLastArchivedId(null);
      setActionMsg('Loan application restored.');
      if (onRefresh) await onRefresh();
    } catch (err) {
      setActionError(err.message);
    }
  }

  const displayedLoans = filteredLoans ?? history.loans;

  const doughnutData = useMemo(() => ({
    labels: ['Approved', 'Manual Approval', 'Rejected'],
    datasets: [{ data: [stats.approved, stats.risky, stats.rejected], backgroundColor: ['#16a34a', '#f59e0b', '#ef4444'], borderWidth: 0 }],
  }), [history]);

  const barData = useMemo(() => ({
    labels: history.loans.slice(0, 6).reverse().map((loan) => new Date(loan.created_at).toLocaleDateString()),
    datasets: [{ label: 'Risk score', data: history.loans.slice(0, 6).reverse().map((loan) => loan.risk_score), backgroundColor: '#2563eb', borderRadius: 8 }],
  }), [history]);

  return (
    <section className="dashboard">
      <div className="section-head">
        <div>
          <span className="eyebrow"><Clock3 size={16} /> Real-time decisioning</span>
          <h2>Welcome back, {user.name}</h2>
        </div>
        <button className="primary-btn" onClick={onApply}>New Application <ChevronRight size={18} /></button>
      </div>

      {/* KPI Stats */}
      <div className="stat-grid">
        <Stat icon={CircleDollarSign} label="Applications" value={stats.total} />
        <Stat icon={CheckCircle2} label="Approved" value={stats.approved} tone="green" />
        <Stat icon={ShieldAlert} label="Manual Approval" value={stats.risky} tone="amber" />
        <Stat icon={XCircle} label="Rejected" value={stats.rejected} tone="red" />
        <Stat icon={Target} label="Approval Rate" value={`${approvalRate}%`} tone={approvalRate >= 60 ? 'green' : approvalRate >= 30 ? 'amber' : 'red'} />
        <Stat icon={ShieldCheck} label="Avg Confidence" value={formatPercent(stats.avg_confidence)} />
      </div>

      {/* Charts */}
      <div className="analytics-grid">
        <div className="panel">
          <h3>Approval distribution</h3>
          <div className="chart-box chart-box-donut">
            <Doughnut data={doughnutData} options={{ responsive: true, maintainAspectRatio: false, cutout: '70%', plugins: { legend: { position: 'bottom' } } }} />
          </div>
        </div>
        <div className="panel">
          <h3>Risk score trend</h3>
          <div className="chart-box">
            <Bar data={barData} options={{ responsive: true, maintainAspectRatio: false, scales: { y: { min: 0, max: 100 } } }} />
          </div>
        </div>
      </div>

      {/* Financial Health */}
      {stats.avg_risk !== undefined && (
        <div className="panel">
          <h3 className="panel-heading"><Heart size={17} /> Financial Health Overview</h3>
          <div className="fin-health-grid">
            <FinHealthBar label="Avg Risk Score" value={stats.avg_risk} max={100} tone={stats.avg_risk < 35 ? 'green' : stats.avg_risk < 65 ? 'amber' : 'red'} />
            <FinHealthBar label="Avg Confidence" value={stats.avg_confidence} max={100} tone="blue" />
            <FinHealthBar label="Approval Rate" value={approvalRate} max={100} tone={approvalRate >= 50 ? 'green' : 'amber'} />
          </div>
        </div>
      )}

      {/* Recent applications */}
      <div className="panel">
        <div className="panel-title-row">
          <h3>Recent applications</h3>
          <div className="table-controls">
            <select aria-label="Filter applications by status" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)}>
              <option value="">All statuses</option>
              <option value="Approved">Approved</option>
              <option value="Manual Approval">Manual Approval</option>
              <option value="Rejected">Rejected</option>
            </select>
            <select aria-label="Sort applications" value={sortBy} onChange={(event) => setSortBy(event.target.value)}>
              <option value="newest">Newest first</option>
              <option value="oldest">Oldest first</option>
              <option value="risk_desc">Highest risk</option>
              <option value="amount_desc">Highest amount</option>
            </select>
          </div>
        </div>
        {actionError && <div className="error"><XCircle size={16} /> {actionError}</div>}
        {actionMsg && (
          <div className="notice-banner">
            <span>{actionMsg}</span>
            {lastArchivedId && (
              <button type="button" className="table-action-btn" onClick={() => restoreLoan(lastArchivedId)}>
                <RotateCcw size={14} /> Restore
              </button>
            )}
          </div>
        )}
        <HistoryTable
          loans={displayedLoans}
          onView={(loan) => onViewLoan && onViewLoan(loan.id)}
          onEdit={openEditModal}
          onArchive={(loan) => archiveLoan(loan.id)}
        />
      </div>

      {editingLoan && (
        <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Edit loan application">
          <div className="modal-card">
            <div className="modal-head">
              <h3>Edit &amp; Re-score Application #{editingLoan.id}</h3>
              <button type="button" className="icon-btn" onClick={() => setEditingLoan(null)} aria-label="Close"><X size={18} /></button>
            </div>
            <form onSubmit={submitEdit}>
              <label>Loan amount (₹)</label>
              <input type="number" min="1" value={editForm.loan_amount} onChange={(e) => setEditForm((f) => ({ ...f, loan_amount: e.target.value }))} required />
              <label>Loan tenure (months, 12–360)</label>
              <input type="number" min="12" max="360" value={editForm.loan_tenure_months} onChange={(e) => setEditForm((f) => ({ ...f, loan_tenure_months: e.target.value }))} required />
              <label>Existing EMIs / loans (₹)</label>
              <input type="number" min="0" value={editForm.existing_loans} onChange={(e) => setEditForm((f) => ({ ...f, existing_loans: e.target.value }))} required />
              <label>Applicant notes</label>
              <textarea rows={3} value={editForm.review_notes} onChange={(e) => setEditForm((f) => ({ ...f, review_notes: e.target.value }))} placeholder="Optional notes for your application" />
              <div className="modal-actions">
                <button type="button" className="secondary-btn" onClick={() => setEditingLoan(null)}>Cancel</button>
                <button type="submit" className="primary-btn" disabled={savingEdit}>{savingEdit ? <span className="spinner" /> : 'Save & Re-score'}</button>
              </div>
            </form>
          </div>
        </div>
      )}
    </section>
  );
}

function FinHealthBar({ label, value, max = 100, tone = 'blue' }) {
  const pct = Math.min(100, Math.round((value / max) * 100));
  return (
    <div className="fin-health-bar">
      <div className="fin-health-bar-header"><span>{label}</span><strong>{Math.round(value)}</strong></div>
      <div className="fin-health-track"><div className={`fin-health-fill ${tone}`} style={{ width: `${pct}%` }} /></div>
    </div>
  );
}

function Stat({ icon: Icon, label, value, tone = 'blue' }) {
  return <div className={`stat-card ${tone}`}><Icon /><span>{label}</span><strong>{value}</strong></div>;
}

function LoanRow({ loan }) {
  return (
    <div className="loan-row">
      <div className="loan-row-primary"><strong>{currency(loan.loan_amount)}</strong><span>{loan.user_email || new Date(loan.created_at).toLocaleDateString()}</span></div>
      <div className="loan-row-metric"><span>Credit</span><strong className="num">{loan.credit_score}</strong></div>
      <div className="loan-row-metric"><span>Risk</span><strong className="num">{loan.risk_score}</strong></div>
      <span className={`status loan-row-status ${(loan.status || '').toLowerCase().replace(/\s+/g, '-')}`}>{loan.status}</span>
    </div>
  );
}

function HistoryTable({ loans, onView, onEdit, onArchive }) {
  if (loans.length === 0) {
    return <p className="muted">No applications yet. Run your first AI decision.</p>;
  }
  return (
    <div className="admin-table">
      <div className="admin-row user-history header">
        <span>Date</span><span>Amount</span><span>Employment</span><span>Status</span><span>Risk</span><span>Confidence</span><span>Actions</span>
      </div>
      {loans.map((loan) => (
        <div className="admin-row user-history" key={loan.id}>
          <span data-label="Date">{new Date(loan.created_at).toLocaleDateString()}</span>
          <span data-label="Amount">{currency(loan.loan_amount)}</span>
          <span data-label="Employment" style={{textTransform:'capitalize'}}>{loan.employment_status || '—'}</span>
          <span data-label="Status"><span className={`status ${(loan.status || '').toLowerCase().replace(/\s+/g, '-')}`}>{loan.status}</span></span>
          <span data-label="Risk">{loan.risk_score}/100</span>
          <span data-label="Confidence">{formatPercent(loan.confidence_score)}</span>
          <span data-label="Actions" className="row-actions">
            {onView && <button type="button" className="table-action-btn" onClick={() => onView(loan)} title="View details"><Eye size={14} /> View</button>}
            {onEdit && <button type="button" className="table-action-btn" onClick={() => onEdit(loan)} title="Edit & re-score"><Edit3 size={14} /> Edit</button>}
            {onArchive && <button type="button" className="table-action-btn danger" onClick={() => onArchive(loan)} title="Archive"><Trash2 size={14} /></button>}
          </span>
        </div>
      ))}
    </div>
  );
}

// Salary bands — mirrors underwriting_engine.py SALARY_BANDS exactly
const SALARY_BANDS_JS = [
  { minAge: 20, maxAge: 22, normalMin: 8000,  normalMax: 35000,  warningAbove: 35000,  reviewAbove: 40000,  rejectAbove: 60000  },
  { minAge: 23, maxAge: 25, normalMin: 15000, normalMax: 60000,  warningAbove: 60000,  reviewAbove: 70000,  rejectAbove: 90000  },
  { minAge: 26, maxAge: 30, normalMin: 20000, normalMax: 120000, warningAbove: 120000, reviewAbove: 140000, rejectAbove: 180000 },
  { minAge: 31, maxAge: 40, normalMin: 25000, normalMax: 250000, warningAbove: 250000, reviewAbove: 280000, rejectAbove: 350000 },
  { minAge: 41, maxAge: 55, normalMin: 25000, normalMax: 400000, warningAbove: 400000, reviewAbove: 450000, rejectAbove: 550000 },
];

function getSalaryValidation(age, income) {
  if (!age || !income) return null;
  const band = SALARY_BANDS_JS.find((b) => age >= b.minAge && age <= b.maxAge);
  if (!band) return null;
  const inc = Number(income);
  if (!inc) return null;
  if (inc > band.rejectAbove) {
    return { level: 'reject', icon: '\u274C', label: 'Manual Review', message: `Income \u20B9${inc.toLocaleString('en-IN')} is not realistic for age ${age}. Expected up to \u20B9${band.normalMax.toLocaleString('en-IN')}.` };
  }
  if (inc > band.reviewAbove) {
    return { level: 'review', icon: '\u274C', label: 'Manual Review', message: `Income is unusually high for age ${age} and will need verification. Expected \u20B9${band.normalMin.toLocaleString('en-IN')}\u2013\u20B9${band.normalMax.toLocaleString('en-IN')}.` };
  }
  if (inc > band.warningAbove) {
    return { level: 'warning', icon: '\u26A0\uFE0F', label: 'Warning', message: `Salary is above the typical range for age ${age}. Expected \u20B9${band.normalMin.toLocaleString('en-IN')}\u2013\u20B9${band.normalMax.toLocaleString('en-IN')}.` };
  }
  if (inc < band.normalMin) {
    return { level: 'warning', icon: '\u26A0\uFE0F', label: 'Warning', message: `Income \u20B9${inc.toLocaleString('en-IN')} is below the typical range for age ${age}. Expected \u20B9${band.normalMin.toLocaleString('en-IN')}\u2013\u20B9${band.normalMax.toLocaleString('en-IN')}.` };
  }
  return { level: 'normal', icon: '\u2714', label: 'Normal', message: `Income is within the expected range for age ${age} (\u20B9${band.normalMin.toLocaleString('en-IN')}\u2013\u20B9${band.normalMax.toLocaleString('en-IN')}).` };
}

function LoanForm({ onResult, resetToken }) {
  const presetTenureYears = ['1', '2', '3', '5', '10'];
  const defaultForm = {
    age: '',
    income: '',
    credit_score: '',
    employment_status: '',
    // student fields
    student_earning: '',
    income_source: '',
    parent_guardian_income: '',
    sponsor_available: '',
    education: '',
    graduation_year: '',
    scholarship: '',
    education_loan: '',
    financial_support: '',
    monthly_stipend: '',
    // unemployed fields
    source_of_income: '',
    savings_amount: '',
    investments_amount: '',
    rental_income: '',
    emergency_fund: '',
    co_applicant_available: '',
    // salaried fields
    company_name: '',
    work_experience: '',
    // business fields
    business_type: '',
    years_in_business: '',
    ownership_type: '',
    // loan fields
    loan_amount: '',
    existing_loans: '',
    loan_type: '',
    previous_loan: '',
    previous_loan_amount: '',
    loan_tenure: '',
  };
  const [form, setForm] = useState(defaultForm);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [scenario, setScenario] = useState(null);
  const [scenarioError, setScenarioError] = useState('');
  const [simulating, setSimulating] = useState(false);
  const [tenureMode, setTenureMode] = useState('list');
  const [customTenureYears, setCustomTenureYears] = useState('');
  const [selectedTenureYears, setSelectedTenureYears] = useState('');
  const ageValue = Number(form.age);
  const ageError = form.age && (ageValue < 20 || ageValue > 55) ? 'Eligible age must be between 20 and 55 years.' : '';
  const salaryValidation = form.employment_status === 'salaried' && form.age && form.income
    ? getSalaryValidation(ageValue, form.income)
    : null;
  const salaryBlocksSubmit = salaryValidation?.level === 'reject';
  const predictionDisabled = loading || Boolean(ageError) || salaryBlocksSubmit;

  function resetForm() {
    setForm(defaultForm);
    setError('');
    setLoading(false);
    setScenario(null);
    setScenarioError('');
    setSimulating(false);
    setTenureMode('list');
    setCustomTenureYears('');
    setSelectedTenureYears('');
  }

  useEffect(() => {
    resetForm();
  }, [resetToken]);

  function update(key, value) {
    setForm((current) => {
      const newForm = { ...current, [key]: value };

      if (key === 'previous_loan' && value === 'No') {
        newForm.previous_loan_amount = '';
      }
      if (key === 'employment_status') {
        Object.assign(newForm, {
          income: '',
          // student
          student_earning: '',
          income_source: '',
          parent_guardian_income: '',
          sponsor_available: '',
          education: '',
          graduation_year: '',
          scholarship: '',
          education_loan: '',
          financial_support: '',
          monthly_stipend: '',
          // unemployed
          source_of_income: '',
          savings_amount: '',
          investments_amount: '',
          rental_income: '',
          emergency_fund: '',
          co_applicant_available: '',
          // salaried
          company_name: '',
          work_experience: '',
          // business
          business_type: '',
          years_in_business: '',
          ownership_type: '',
        });
      }
      if (key === 'student_earning') {
        newForm.income = '';
        newForm.income_source = '';
        newForm.parent_guardian_income = '';
        newForm.sponsor_available = '';
      }

      return newForm;
    });
  }

  function selectTenure(value) {
    if (value === 'other') {
      setTenureMode('custom');
      setError('');
      setSelectedTenureYears('');
      update('loan_tenure', '');
      return;
    }

    setTenureMode('list');
    setSelectedTenureYears(value);
    setCustomTenureYears('');
    update('loan_tenure', String(Number(value) * 12));
  }

  function handleCustomTenure(value) {
    const sanitized = value.replace(/\D/g, '');
    setCustomTenureYears(sanitized);
    setError('');
    if (!sanitized) return;

    const years = Number(sanitized);
    if (years >= 1 && years <= 30) {
      update('loan_tenure', String(years * 12));
    }
  }

  function usePresetTenure() {
    setTenureMode('list');
    setCustomTenureYears('');
    setError('');
    update('loan_tenure', String(Number(selectedTenureYears) * 12));
  }

  function buildPayload(strict = false) {
    const required = ['age', 'credit_score', 'loan_amount', 'loan_type', 'employment_status', 'previous_loan'];
    if (required.some((field) => !String(form[field] ?? '').trim())) return null;
    if (ageError) {
      if (strict) setError(ageError);
      return null;
    }

    const employmentRequired = [];
    if (form.employment_status === 'student') {
      employmentRequired.push('student_earning', 'education', 'graduation_year', 'scholarship', 'education_loan');
      if (form.student_earning === 'Yes') {
        employmentRequired.push('income', 'income_source');
      }
      if (form.student_earning === 'No') {
        employmentRequired.push('parent_guardian_income', 'sponsor_available');
      }
    } else if (form.employment_status === 'unemployed') {
      employmentRequired.push('income', 'source_of_income', 'savings_amount', 'investments_amount', 'sponsor_available', 'co_applicant_available');
    } else if (form.employment_status === 'salaried') {
      employmentRequired.push('income', 'company_name', 'work_experience');
    } else if (form.employment_status === 'business') {
      employmentRequired.push('income', 'business_type', 'years_in_business', 'ownership_type');
    }

    const missingEmploymentField = employmentRequired.find((field) => !String(form[field] ?? '').trim());
    if (missingEmploymentField) {
      if (strict) {
        setError('Please complete all employment details before submitting.');
      }
      return null;
    }

    let tenureMonths = form.loan_tenure;
    if (tenureMode === 'custom') {
      if (!customTenureYears) return null;
      const years = Number(customTenureYears);
      if (!Number.isInteger(years) || years < 1 || years > 30) {
        if (strict) {
          setError('Loan tenure must be between 1 and 30 years.');
        }
        return null;
      }
      tenureMonths = String(years * 12);
    }

    if (form.previous_loan === 'Yes' && !String(form.previous_loan_amount || '').trim()) {
      if (strict) {
        setError('Please enter your previous loan amount.');
      }
      return null;
    }

    return {
      ...form,
      income: form.employment_status === 'student' && form.student_earning === 'No' ? '' : form.income,
      existing_loans: form.existing_loans || '0',
      loan_tenure: tenureMonths,
    };
  }

  useEffect(() => {
    const payload = buildPayload(false);
    if (!payload) {
      setScenario(null);
      setScenarioError('');
      return undefined;
    }

    const timeoutId = window.setTimeout(async () => {
      setSimulating(true);
      try {
        const data = await api('/api/simulate', { method: 'POST', body: JSON.stringify(payload) });
        setScenario(data);
        setScenarioError('');
      } catch (err) {
        setScenario(null);
        setScenarioError(err.message);
      } finally {
        setSimulating(false);
      }
    }, 280);

    return () => window.clearTimeout(timeoutId);
  }, [form, tenureMode, customTenureYears, selectedTenureYears]);

  async function submit(event) {
    event.preventDefault();
    setError('');
    const payload = buildPayload(true);
    if (!payload) return;

    setLoading(true);
    try {
      const data = await api('/api/predict', { method: 'POST', body: JSON.stringify(payload) });
      onResult(data, payload);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="form-layout">
      <div className="form-intro">
        <span className="eyebrow"><PieChart size={16} /> AI underwriting</span>
        <h2>Loan Application</h2>
        <p>Enter your details and choose a loan tenure. We'll calculate your EMI and provide an instant decision with explainable reasoning.</p>
        <div className="panel simulator-panel">
          <div className="simulator-head">
            <div>
              <span className="muted">What-if simulator</span>
              <h3>Live affordability preview</h3>
            </div>
            {simulating && <span className="muted">Refreshing...</span>}
          </div>
          {scenario ? (
            <>
              <div className="preview-score">
                <RiskMeter score={scenario.risk_score} />
                <div className="preview-copy">
                  <strong>{scenario.status}</strong>
                  <span>{formatPercent(scenario.approval_probability)} approval probability</span>
                  <span>{formatPercent(scenario.confidence_score)} confidence</span>
                </div>
              </div>
              <div className="metric-grid compact">
                <Metric label="EMI" value={currency(scenario.calculated_emi)} />
                <Metric label="Rate" value={formatPercent(scenario.interest_rate)} />
                <Metric label="DTI" value={formatPercent(scenario.metrics.dti_ratio)} />
                <Metric label="EMI / Income" value={formatPercent(scenario.metrics.emi_to_income_ratio)} />
              </div>
              <p className="muted preview-note">{scenario.top_factors[0]?.title || 'Fill in the form to preview the strongest underwriting signal.'}</p>
            </>
          ) : (
            <p className="muted preview-note">{scenarioError || 'The simulator will start once the key affordability fields are filled.'}</p>
          )}
        </div>
      </div>
      <form className="loan-form" onSubmit={submit}>
        <Field
          label="Age"
          value={form.age}
          onChange={(value) => update('age', value)}
          placeholder="28"
          min="20"
          max="55"
          invalid={Boolean(ageError)}
          describedBy="age-validation-message"
        />
        {ageError && <div id="age-validation-message" className="field-error">{ageError}</div>}
        <Field label="Credit score" value={form.credit_score} onChange={(value) => update('credit_score', value)} placeholder="720" />
        <label>Employment status</label>
        <select value={form.employment_status} onChange={(event) => update('employment_status', event.target.value)} required>
          <option value="" disabled>Select employment status</option>
          <option value="salaried">Salaried</option>
          <option value="business">Business</option>
          <option value="student">Student</option>
          <option value="unemployed">Unemployed</option>
        </select>

        {form.employment_status === 'student' && (
          <div className="conditional-fields">
            <TextField label="Course / Degree" value={form.education} onChange={(value) => update('education', value)} placeholder="B.Tech, MBA, B.Com..." />
            <Field label="Expected graduation year" value={form.graduation_year} onChange={(value) => update('graduation_year', value)} placeholder="2026" min="2020" max="2035" />
            <label>Scholarship available?</label>
            <select value={form.scholarship} onChange={(event) => update('scholarship', event.target.value)} required>
              <option value="" disabled>Select an option</option>
              <option value="Yes">Yes</option>
              <option value="No">No</option>
            </select>
            <label>Existing education loan?</label>
            <select value={form.education_loan} onChange={(event) => update('education_loan', event.target.value)} required>
              <option value="" disabled>Select an option</option>
              <option value="Yes">Yes</option>
              <option value="No">No</option>
            </select>
            <label>Are you currently earning?</label>
            <select value={form.student_earning} onChange={(event) => update('student_earning', event.target.value)} required>
              <option value="" disabled>Select an option</option>
              <option value="Yes">Yes</option>
              <option value="No">No</option>
            </select>
            {form.student_earning === 'Yes' && (
              <>
                <Field label="Monthly income / stipend (₹)" value={form.income} onChange={(value) => update('income', value)} placeholder="18000" />
                <label>Income source</label>
                <select value={form.income_source} onChange={(event) => update('income_source', event.target.value)} required>
                  <option value="" disabled>Select income source</option>
                  <option value="Internship">Internship</option>
                  <option value="Freelancing">Freelancing</option>
                  <option value="Part-time">Part-time</option>
                </select>
                <Field label="Monthly stipend (₹)" value={form.monthly_stipend} onChange={(value) => update('monthly_stipend', value)} placeholder="15000" />
              </>
            )}
            {form.student_earning === 'No' && (
              <>
                <Field label="Parent / Guardian income (₹)" value={form.parent_guardian_income} onChange={(value) => update('parent_guardian_income', value)} placeholder="65000" />
                <TextField label="Source of financial support" value={form.financial_support} onChange={(value) => update('financial_support', value)} placeholder="Parents, scholarship fund, employer..." />
                <label>Sponsor available?</label>
                <select value={form.sponsor_available} onChange={(event) => update('sponsor_available', event.target.value)} required>
                  <option value="" disabled>Select an option</option>
                  <option value="Yes">Yes</option>
                  <option value="No">No</option>
                </select>
              </>
            )}
          </div>
        )}

        {form.employment_status === 'unemployed' && (
          <div className="conditional-fields">
            <Field label="Declared monthly income (₹)" value={form.income} onChange={(value) => update('income', value)} placeholder="25000" />
            <TextField label="Source of income" value={form.source_of_income} onChange={(value) => update('source_of_income', value)} placeholder="Rent, investments, family support" />
            <Field label="Savings amount (₹)" value={form.savings_amount} onChange={(value) => update('savings_amount', value)} placeholder="150000" />
            <Field label="Investments (₹)" value={form.investments_amount} onChange={(value) => update('investments_amount', value)} placeholder="50000" />
            <Field label="Rental income / month (₹)" value={form.rental_income} onChange={(value) => update('rental_income', value)} placeholder="0" />
            <Field label="Emergency fund (₹)" value={form.emergency_fund} onChange={(value) => update('emergency_fund', value)} placeholder="0" />
            <label>Sponsor available?</label>
            <select value={form.sponsor_available} onChange={(event) => update('sponsor_available', event.target.value)} required>
              <option value="" disabled>Select an option</option>
              <option value="Yes">Yes</option>
              <option value="No">No</option>
            </select>
            <label>Co-applicant available?</label>
            <select value={form.co_applicant_available} onChange={(event) => update('co_applicant_available', event.target.value)} required>
              <option value="" disabled>Select an option</option>
              <option value="Yes">Yes</option>
              <option value="No">No</option>
            </select>
          </div>
        )}

        {form.employment_status === 'salaried' && (
          <div className="conditional-fields">
            <Field
              label="Monthly income (₹)"
              value={form.income}
              onChange={(value) => update('income', value)}
              placeholder="65000"
              invalid={salaryValidation?.level === 'reject' || salaryValidation?.level === 'review'}
            />
            {salaryValidation && (
              <div className={`salary-validation-hint salary-hint-${salaryValidation.level}`}>
                <span className="salary-hint-icon">{salaryValidation.icon}</span>
                <span className="salary-hint-label">{salaryValidation.label}</span>
                <span className="salary-hint-msg">{salaryValidation.message}</span>
              </div>
            )}
            <TextField label="Company name" value={form.company_name} onChange={(value) => update('company_name', value)} placeholder="Company name" />
            <Field label="Work experience (years)" value={form.work_experience} onChange={(value) => update('work_experience', value)} placeholder="3" />
          </div>
        )}

        {form.employment_status === 'business' && (
          <div className="conditional-fields">
            <Field label="Monthly business income (₹)" value={form.income} onChange={(value) => update('income', value)} placeholder="85000" />
            <TextField label="Business type" value={form.business_type} onChange={(value) => update('business_type', value)} placeholder="Retail, consulting, services" />
            <Field label="Years in business" value={form.years_in_business} onChange={(value) => update('years_in_business', value)} placeholder="4" />
            <label>Ownership type</label>
            <select value={form.ownership_type} onChange={(event) => update('ownership_type', event.target.value)} required>
              <option value="" disabled>Select ownership type</option>
              <option value="Startup">Startup</option>
              <option value="Partnership">Partnership</option>
              <option value="LLP">LLP</option>
              <option value="Private Limited">Private Limited</option>
              <option value="Proprietorship">Proprietorship</option>
              <option value="Inherited">Inherited</option>
            </select>
          </div>
        )}

        <Field label="Loan amount (₹)" value={form.loan_amount} onChange={(value) => update('loan_amount', value)} placeholder="350000" />
        <Field label="Existing EMIs / loans outstanding (₹)" value={form.existing_loans} onChange={(value) => update('existing_loans', value)} placeholder="15000" />
        
        <label>Loan type</label>
        <select value={form.loan_type} onChange={(event) => update('loan_type', event.target.value)} required>
          <option value="" disabled>Select loan type</option>
          <option value="Personal Loan">Personal Loan</option>
          <option value="Home Loan">Home Loan</option>
          <option value="Vehicle Loan">Vehicle Loan</option>
          <option value="Education Loan">Education Loan</option>
        </select>
        
        <label>Do you have any previous loan?</label>
        <select value={form.previous_loan} onChange={(event) => update('previous_loan', event.target.value)} required>
          <option value="" disabled>Select an option</option>
          <option value="No">No</option>
          <option value="Yes">Yes</option>
        </select>
        
        {form.previous_loan === 'Yes' && (
          <Field label="Previous loan amount (₹)" value={form.previous_loan_amount} onChange={(value) => update('previous_loan_amount', value)} placeholder="Enter previous loan amount" />
        )}

        <label>Loan tenure</label>
        <div className={`tenure-smart-field ${tenureMode === 'custom' ? 'is-custom' : ''}`}>
          <div className="tenure-field-stage">
            {tenureMode === 'list' ? (
              <select
                value={selectedTenureYears}
                onChange={(event) => selectTenure(event.target.value)}
                required
              >
                <option value="" disabled>Select tenure in years</option>
                {presetTenureYears.map((years) => (
                  <option key={years} value={years}>{years} {years === '1' ? 'year' : 'years'}</option>
                ))}
                <option value="other">Other...</option>
              </select>
            ) : (
              <div className="tenure-custom-entry">
                <input
                  type="number"
                  min="1"
                  max="30"
                  step="1"
                  inputMode="numeric"
                  value={customTenureYears}
                  onChange={(event) => handleCustomTenure(event.target.value)}
                  placeholder="Enter tenure in years"
                />
                <button type="button" className="tenure-back-btn" onClick={usePresetTenure}>
                  ← Choose from list
                </button>
              </div>
            )}
          </div>
        </div>

        {error && <div className="error"><XCircle size={16} /> {error}</div>}
        <button className="primary-btn full" disabled={predictionDisabled}>{loading ? <span className="spinner" /> : 'Get AI Decision'}</button>
      </form>
    </section>
  );
}

function Field({ label, value, onChange, placeholder, min = '0', max, invalid = false, describedBy }) {
  return (
    <>
      <label>{label}</label>
      <input
        type="number"
        min={min}
        max={max}
        className={invalid ? 'field-invalid' : ''}
        aria-invalid={invalid ? 'true' : 'false'}
        aria-describedby={describedBy}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        placeholder={placeholder}
        required
      />
    </>
  );
}

function TextField({ label, value, onChange, placeholder }) {
  return (
    <>
      <label>{label}</label>
      <input type="text" value={value} onChange={(event) => onChange(event.target.value)} placeholder={placeholder} required />
    </>
  );
}

function Metric({ label, value }) {
  return <div className="metric-card"><span>{label}</span><strong>{value}</strong></div>;
}

function RiskMeter({ score }) {
  const clamped = Math.max(0, Math.min(100, Number(score || 0)));
  const color = clamped < 35 ? '#15803d' : clamped < 65 ? '#b45309' : '#b91c1c';
  const radius = 44;
  const circumference = 2 * Math.PI * radius;
  const dashOffset = circumference * (1 - clamped / 100);
  return (
    <div className="risk-ring-wrap" role="img" aria-label={`Risk score ${Math.round(clamped)} out of 100`}>
      <svg className="risk-ring-svg" viewBox="0 0 112 112" width="112" height="112">
        <circle className="risk-ring-track" cx="56" cy="56" r={radius} strokeWidth="9" fill="none" />
        <circle
          className="risk-ring-progress"
          cx="56"
          cy="56"
          r={radius}
          strokeWidth="9"
          fill="none"
          stroke={color}
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={dashOffset}
          transform="rotate(-90 56 56)"
        />
      </svg>
      <div className="risk-ring-value">
        <span className="num">{Math.round(clamped)}</span>
        <small>/ 100</small>
      </div>
    </div>
  );
}

function ConfidenceBar({ value }) {
  const pct = Math.min(100, Math.max(0, Number(value || 0)));
  const color = pct >= 70 ? '#15803d' : pct >= 45 ? '#b45309' : '#b91c1c';
  return (
    <div className="confidence-bar-wrap">
      <div className="confidence-bar-header">
        <span>Model Confidence</span>
        <strong className="num" style={{ color }}>{pct.toFixed(1)}%</strong>
      </div>
      <div className="confidence-track">
        <div className="confidence-fill" style={{ width: `${pct}%`, background: color }} />
      </div>
      <span className="confidence-label">{pct >= 70 ? 'High confidence' : pct >= 45 ? 'Moderate confidence' : 'Low confidence — manual review advised'}</span>
    </div>
  );
}

function RatioBar({ label, value, good, warn, format = 'percent' }) {
  const display = format === 'percent' ? `${(value * 100).toFixed(1)}%` : value.toFixed(2);
  const tone = value <= good ? 'green' : value <= warn ? 'amber' : 'red';
  const pct = Math.min(100, Math.round(value * 100));
  return (
    <div className="ratio-row">
      <div className="ratio-row-header"><span>{label}</span><strong className={`ratio-val ${tone}`}>{display}</strong></div>
      <div className="ratio-track"><div className={`ratio-fill ${tone}`} style={{ width: `${Math.min(pct, 100)}%` }} /></div>
    </div>
  );
}

const SEVERITY_META = {
  reject:   { cls: 'sev-reject',   label: 'Reject Rule' },
  review:   { cls: 'sev-review',   label: 'Review Flag' },
  warning:  { cls: 'sev-warning',  label: 'Risk Factor' },
  positive: { cls: 'sev-positive', label: 'Positive' },
};

const IMPACT_META = {
  High:   { cls: 'impact-high',   icon: AlertTriangle },
  Medium: { cls: 'impact-medium', icon: Info },
  Low:    { cls: 'impact-low',    icon: ThumbsUp },
};

const TIMELINE_STEPS = [
  { id: 'collection', label: 'Data Collection', desc: 'Application fields captured and validated' },
  { id: 'consistency', label: 'Consistency Check', desc: 'Cross-field logical validation' },
  { id: 'ml', label: 'ML Scoring', desc: 'Random Forest ensemble probability computed' },
  { id: 'financial', label: 'Financial Ratios', desc: 'DTI, EMI ratio, affordability scored' },
  { id: 'underwriting', label: 'Underwriting Rules', desc: 'Employment-specific business rules applied' },
  { id: 'decision', label: 'Final Decision', desc: 'Combined risk score determines outcome' },
];

function Result({ result, onApply, onBack }) {
  if (!result) return (
    <section className="panel empty-state">
      <h2>No result yet</h2>
      <button className="primary-btn" onClick={onApply}>Create Application</button>
    </section>
  );

  const approved  = result.status === 'Approved';
  const risky     = result.status === 'Risky';
  const manual    = result.status === 'Manual Approval' || result.status === 'Manual Review';
  const rejected  = result.status === 'Rejected' || result.status === 'Reject';

  const toneClass = approved ? 'approved-bg' : risky || manual ? 'risky-bg' : 'rejected-bg';
  const badgeClass = approved ? 'approved' : risky || manual ? 'manual-approval' : 'rejected';
  const toneCopy  = approved
    ? 'This application meets our underwriting and affordability criteria.'
    : manual
      ? 'Application sits in a borderline or flagged band and requires manual approval.'
      : risky
        ? 'Profile is conditionally approvable but needs additional review.'
        : 'Current financial profile does not meet minimum underwriting criteria.';

  const uw         = result.underwriting || {};
  const ratios     = uw.financial_ratios || {};
  const triggered  = uw.triggered_rules || [];
  const recs       = uw.recommendations || [];
  const topFactors = result.top_factors || [];

  const positiveItems = (uw.positive_reasons && uw.positive_reasons.length > 0)
    ? uw.positive_reasons
    : (approved ? (result.reasons || []) : []);
  const positiveSet = new Set(positiveItems);
  const riskItems = [
    ...(uw.risk_factors || []),
    ...(uw.review_reasons || []),
    ...(!approved ? (result.reasons || []) : []),
  ].filter((item, idx, arr) => item && !positiveSet.has(item) && arr.indexOf(item) === idx).slice(0, 5);

  const scoreBreakdown = [
    { label: 'Business Rules',    value: uw.penalty_points   || 0 },
    { label: 'Financial Risk',    value: uw.financial_points  || 0 },
    { label: 'Consistency Flags', value: uw.consistency_points|| 0 },
    { label: 'Stability',         value: uw.stability_points  || 0 },
  ].filter(s => s.value > 0);

  const maxBreakdown = Math.max(...scoreBreakdown.map(s => s.value), 1);

  return (
    <section className="result-grid">

      {/* ── Executive Decision Banner ── */}
      <div className={`panel result-wide decision-panel ${toneClass}`}>
        <div className="decision-head">
          <div className="decision-copy">
            <div className="decision-status-row">
              <span className={`status decision-pill ${badgeClass}`}>
                {approved ? <CheckCircle2 size={15} /> : (manual || risky) ? <ShieldAlert size={15} /> : <XCircle size={15} />}
                {result.status}
              </span>
              <span className="decision-kicker">Underwriting Decision Summary</span>
            </div>
            <h2>{result.status}</h2>
            <p>{toneCopy}</p>
          </div>
          <div className="decision-actions">
            {onBack && <button className="ghost-btn" onClick={onBack}>Back to Dashboard</button>}
            <button className="secondary-btn" onClick={onApply}>New Scenario</button>
          </div>
        </div>
        <div className="metric-grid decision-metrics">
          <Metric label="Monthly EMI"     value={currency(result.calculated_emi ?? result.monthly_emi)} />
          <Metric label="Interest Rate"   value={formatPercent(result.interest_rate)} />
          <Metric label="Approval Odds"   value={formatPercent(result.approval_probability)} />
          <Metric label="Confidence"      value={formatPercent(result.confidence_score)} />
        </div>
      </div>

      {/* ── Left Column: Risk, Health & Timeline ── */}
      <div className="result-col">
        <div className="panel risk-card">
          <div className="panel-title-row">
            <h3><ShieldCheck size={17} /> Risk &amp; Score Assessment</h3>
            <span className={`status ${(result.risk_category || '').toLowerCase().replace(/\s+/g, '-')}`}>{result.risk_category}</span>
          </div>
          <div className="risk-summary-row">
            <RiskMeter score={result.risk_score} />
            <div className="risk-summary-details">
              <ConfidenceBar value={result.confidence_score} />
            </div>
          </div>
          {scoreBreakdown.length > 0 && (
            <div className="breakdown-block">
              <div className="breakdown-head">
                <strong>Score Breakdown</strong>
                <span>Lower penalty points = lower risk</span>
              </div>
              {scoreBreakdown.map(s => (
                <div className="breakdown-row" key={s.label}>
                  <span>{s.label}</span>
                  <div className="breakdown-track">
                    <div className="breakdown-fill" style={{ width: `${Math.round(s.value / maxBreakdown * 100)}%` }} />
                  </div>
                  <strong className="num">{s.value} pts</strong>
                </div>
              ))}
              <div className="breakdown-total">Total Risk Score: <strong className="num">{result.risk_score}/100</strong></div>
            </div>
          )}
        </div>

        <div className="panel">
          <h3 className="panel-heading"><Activity size={17} /> Financial Health</h3>
          {ratios.affordability_score !== undefined && (
            <div className="afford-score-badge">
              <span>Affordability Score</span>
              <strong className={`num ${ratios.affordability_score >= 70 ? 'green-text' : ratios.affordability_score >= 45 ? 'amber-text' : 'red-text'}`}>
                {ratios.affordability_score}/100
              </strong>
            </div>
          )}
          <div className="ratio-list">
            {ratios.debt_to_income      !== undefined && <RatioBar label="Debt-to-Income"      value={ratios.debt_to_income}      good={0.35} warn={0.50} />}
            {ratios.emi_ratio           !== undefined && <RatioBar label="EMI Ratio"           value={ratios.emi_ratio}           good={0.30} warn={0.40} />}
            {ratios.existing_loan_ratio !== undefined && <RatioBar label="Existing Loan Ratio" value={ratios.existing_loan_ratio} good={0.20} warn={0.35} />}
            {ratios.savings_ratio       !== undefined && <RatioBar label="Savings Coverage"    value={ratios.savings_ratio}       good={0.20} warn={0.10} format="decimal" />}
          </div>
          <div className="metric-grid compact">
            <Metric label="DTI"         value={formatPercent(result.metrics?.dti_ratio)} />
            <Metric label="EMI / Income" value={formatPercent(result.metrics?.emi_to_income_ratio)} />
            <Metric label="Utilization" value={formatPercent(result.metrics?.credit_utilization)} />
            <Metric label="Stability"   value={formatPercent(result.metrics?.income_stability_factor)} />
          </div>
        </div>

        <div className="panel">
          <h3 className="panel-heading"><Clock3 size={17} /> Processing Timeline</h3>
          <div className="timeline">
            {TIMELINE_STEPS.map((step, i) => (
              <div className="timeline-step" key={step.id}>
                <div className="timeline-dot num">{i + 1}</div>
                <div className="timeline-content">
                  <strong>{step.label}</strong>
                  <span>{step.desc}</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* ── Right Column: Explanation & Triggered Rules ── */}
      <div className="result-col">
        <div className="panel">
          <h3 className="panel-heading"><Landmark size={17} /> Decision Explanation</h3>
          {result.review_notes && <div className="notice-banner"><strong>Review Notes:</strong> {result.review_notes}</div>}
          {result.warning_message && <div className="warning-banner">{result.warning_message}</div>}
          {uw.manual_review && <div className="review-banner">Manual approval required before final sanction.</div>}
          {positiveItems.length > 0 && (
            <div className="explain-section">
              <span className="explain-label positive"><ThumbsUp size={13} /> Positive Factors</span>
              <ul className="clean-list">
                {positiveItems.map(item => <li key={item}><CheckCircle2 size={15} /> {item}</li>)}
              </ul>
            </div>
          )}
          {riskItems.length > 0 && (
            <div className="explain-section">
              <span className="explain-label negative"><AlertTriangle size={13} /> Risk &amp; Review Factors</span>
              <ul className="clean-list risk-list">
                {riskItems.map(item => <li key={item}><AlertTriangle size={15} /> {item}</li>)}
              </ul>
            </div>
          )}
        </div>

        {triggered.length > 0 && (
          <div className="panel">
            <h3 className="panel-heading"><Target size={17} /> Triggered Rules</h3>
            <div className="triggered-list">
              {triggered.map((t, i) => {
                const meta = SEVERITY_META[t.severity] || SEVERITY_META.warning;
                return (
                  <div className={`triggered-item ${meta.cls}`} key={i}>
                    <div className="triggered-item-header">
                      <span className="triggered-badge">{meta.label}</span>
                    </div>
                    <p>{t.rule}</p>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>

      {/* ── Top Factors ── */}
      {topFactors.length > 0 && (
        <div className="panel result-wide">
          <h3 className="panel-heading"><BarChart3 size={17} /> Top Contributing Factors</h3>
          <div className="factor-grid">
            {topFactors.map((factor) => (
              <div className={`factor-card ${factor.direction}`} key={factor.feature}>
                <strong>{factor.title}</strong>
                <span>{factor.suggestion}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ── Recommendation Cards ── */}
      {recs.length > 0 && (
        <div className="panel result-wide">
          <div className="panel-title-row">
            <h3 className="panel-heading"><TrendingUp size={17} /> Recommendations</h3>
            <button className="secondary-btn" onClick={onApply}>Try another scenario</button>
          </div>
          <div className="rec-grid">
            {recs.map((rec, i) => {
              const meta = IMPACT_META[rec.impact] || IMPACT_META.Low;
              const Icon = meta.icon;
              return (
                <div className={`rec-card ${meta.cls}`} key={i}>
                  <div className="rec-card-header">
                    <Icon size={17} />
                    <strong>{rec.title}</strong>
                    <span className="rec-impact-badge">{rec.impact} Impact</span>
                  </div>
                  <p>{rec.description}</p>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* ── Suggestions fallback ── */}
      {recs.length === 0 && result.suggestions?.length > 0 && (
        <div className="panel result-wide">
          <h3 className="panel-heading"><TrendingUp size={17} /> Suggestions</h3>
          <ul className="clean-list">{result.suggestions.map(item => <li key={item}><CheckCircle2 size={16} /> {item}</li>)}</ul>
          <button className="secondary-btn" onClick={onApply}>Try another scenario</button>
        </div>
      )}

    </section>
  );
}

function AccessDenied({ user }) {
  return (
    <section className="panel access-denied">
      <span className="eyebrow"><ShieldCheck size={16} /> Role protected route</span>
      <h2>Access Denied – Unauthorized Role</h2>
      <p>{user.role === 'admin' ? 'Bank officers can only access the Admin Dashboard and profile area.' : 'Customers can only access the User Dashboard, loan workflow, chatbot, and profile area.'}</p>
    </section>
  );
}

function Profile({ user, onUserUpdated, onLogout, onForgotPassword, onResetPassword, initialEmailVerifyToken = '' }) {
  const [profile, setProfile] = useState(user);
  const [form, setForm] = useState({
    full_name: user.full_name || user.name || '',
    age: user.age ? String(user.age) : '',
    date_of_birth: user.date_of_birth || '',
    bank_name: user.bank_name || '',
    account_holder_name: user.account_holder_name || '',
    profile_picture: user.profile_picture || '',
  });
  const [savingProfile, setSavingProfile] = useState(false);
  const [profileMsg, setProfileMsg] = useState('');
  const [profileError, setProfileError] = useState('');

  // Email change verification state
  const [showEmailChange, setShowEmailChange] = useState(Boolean(initialEmailVerifyToken));
  const [emailChangeForm, setEmailChangeForm] = useState({ new_email: '', current_password: '', token: initialEmailVerifyToken });
  const [emailMsg, setEmailMsg] = useState('');
  const [emailError, setEmailError] = useState('');
  const [savingEmail, setSavingEmail] = useState(false);

  // Change password state
  const [pwForm, setPwForm] = useState({ current_password: '', new_password: '', confirm_password: '' });
  const [pwMsg, setPwMsg] = useState('');
  const [pwError, setPwError] = useState('');
  const [savingPw, setSavingPw] = useState(false);

  // Recovery questions state
  const [catalog, setCatalog] = useState([]);
  const [configuredQuestions, setConfiguredQuestions] = useState([]);
  const [recoverySlots, setRecoverySlots] = useState([
    { question_key: 'favourite_colour', answer: '' },
    { question_key: 'favourite_celebrity', answer: '' },
    { question_key: 'favourite_movie', answer: '' },
  ]);
  const [recoveryPassword, setRecoveryPassword] = useState('');
  const [recoveryMsg, setRecoveryMsg] = useState('');
  const [recoveryError, setRecoveryError] = useState('');
  const [savingRecovery, setSavingRecovery] = useState(false);

  // Recovery verify check state
  const [verifyAnswers, setVerifyAnswers] = useState({});
  const [verifyMsg, setVerifyMsg] = useState('');
  const [verifyError, setVerifyError] = useState('');
  const [verifyingRecovery, setVerifyingRecovery] = useState(false);

  async function loadProfileData() {
    const [profData, recData] = await Promise.all([
      api('/api/profile'),
      api('/api/profile/recovery-questions'),
    ]);
    if (profData.profile) {
      setProfile(profData.profile);
      setForm({
        full_name: profData.profile.full_name || profData.profile.name || '',
        age: profData.profile.age ? String(profData.profile.age) : '',
        date_of_birth: profData.profile.date_of_birth || '',
        bank_name: profData.profile.bank_name || '',
        account_holder_name: profData.profile.account_holder_name || '',
        profile_picture: profData.profile.profile_picture || '',
      });
      if (onUserUpdated) onUserUpdated(profData.profile);
    }
    const cat = recData.catalog || [];
    const conf = recData.configured_questions || [];
    setCatalog(cat);
    setConfiguredQuestions(conf);
    if (conf.length >= 3) {
      setRecoverySlots(conf.map((item) => ({ question_key: item.question_key, answer: '' })));
    } else if (cat.length >= 3) {
      setRecoverySlots([
        { question_key: cat[0].key, answer: '' },
        { question_key: cat[1].key, answer: '' },
        { question_key: cat[2].key, answer: '' },
      ]);
    }
  }

  useEffect(() => {
    loadProfileData().catch((err) => setProfileError(err.message));
  }, []);

  function handleAvatarFile(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type)) {
      setProfileError('Profile picture must be a PNG, JPEG, or WEBP image.');
      return;
    }
    if (file.size > 240_000) {
      setProfileError('Profile picture file must be 240 KB or smaller.');
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === 'string') {
        setProfileError('');
        setForm((current) => ({ ...current, profile_picture: reader.result }));
      }
    };
    reader.readAsDataURL(file);
  }

  async function saveProfile(event) {
    event.preventDefault();
    setProfileMsg('');
    setProfileError('');
    setSavingProfile(true);
    try {
      const data = await api('/api/profile', {
        method: 'PUT',
        body: JSON.stringify({
          full_name: form.full_name.trim(),
          age: form.age ? Number(form.age) : null,
          date_of_birth: form.date_of_birth || '',
          bank_name: form.bank_name.trim(),
          account_holder_name: form.account_holder_name.trim(),
          profile_picture: form.profile_picture.trim(),
        }),
      });
      setProfile(data.profile);
      if (onUserUpdated) onUserUpdated(data.profile);
      setProfileMsg(data.message || 'Profile saved successfully.');
    } catch (err) {
      setProfileError(err.message);
    } finally {
      setSavingProfile(false);
    }
  }

  async function submitEmailChangeRequest(event) {
    event.preventDefault();
    setEmailMsg('');
    setEmailError('');
    setSavingEmail(true);
    try {
      const data = await api('/api/profile/request-email-change', {
        method: 'POST',
        body: JSON.stringify({
          new_email: emailChangeForm.new_email.trim(),
          current_password: emailChangeForm.current_password,
        }),
      });
      setEmailMsg(data.message);
      setEmailChangeForm((cur) => ({ ...cur, current_password: '' }));
      await loadProfileData();
    } catch (err) {
      setEmailError(err.message);
    } finally {
      setSavingEmail(false);
    }
  }

  async function submitVerifyEmailToken(event) {
    event.preventDefault();
    setEmailMsg('');
    setEmailError('');
    setSavingEmail(true);
    try {
      const data = await api('/api/profile/verify-email-change', {
        method: 'POST',
        body: JSON.stringify({ token: emailChangeForm.token.trim() }),
      });
      setEmailMsg(data.message);
      setEmailChangeForm({ new_email: '', current_password: '', token: '' });
      if (window.location.search) window.history.replaceState({}, '', '/');
      await loadProfileData();
    } catch (err) {
      setEmailError(err.message);
    } finally {
      setSavingEmail(false);
    }
  }

  async function submitChangePassword(event) {
    event.preventDefault();
    setPwMsg('');
    setPwError('');
    if (pwForm.new_password !== pwForm.confirm_password) {
      setPwError('New passwords do not match.');
      return;
    }
    setSavingPw(true);
    try {
      const data = await api('/api/change-password', {
        method: 'POST',
        body: JSON.stringify(pwForm),
      });
      setPwMsg(data.message || 'Password updated.');
      setPwForm({ current_password: '', new_password: '', confirm_password: '' });
    } catch (err) {
      setPwError(err.message);
    } finally {
      setSavingPw(false);
    }
  }

  async function saveRecoveryQuestions(event) {
    event.preventDefault();
    setRecoveryMsg('');
    setRecoveryError('');
    setSavingRecovery(true);
    try {
      const data = await api('/api/profile/recovery-questions', {
        method: 'PUT',
        body: JSON.stringify({
          current_password: recoveryPassword,
          questions: recoverySlots,
        }),
      });
      setRecoveryMsg(data.message || 'Recovery questions saved.');
      setRecoveryPassword('');
      setRecoverySlots((slots) => slots.map((s) => ({ ...s, answer: '' })));
      await loadProfileData();
    } catch (err) {
      setRecoveryError(err.message);
    } finally {
      setSavingRecovery(false);
    }
  }

  async function testVerifyRecovery(event) {
    event.preventDefault();
    setVerifyMsg('');
    setVerifyError('');
    setVerifyingRecovery(true);
    try {
      const data = await api('/api/recovery-questions/verify', {
        method: 'POST',
        body: JSON.stringify({ answers: verifyAnswers }),
      });
      setVerifyMsg(data.message || 'Recovery answers verified.');
      setVerifyAnswers({});
    } catch (err) {
      setVerifyError(err.message);
    } finally {
      setVerifyingRecovery(false);
    }
  }

  const displayName = profile.full_name || profile.name || 'Member';
  const initials = displayName.split(/\s+/).map((w) => w[0]).slice(0, 2).join('').toUpperCase() || 'U';

  return (
    <section className="dashboard">
      <div className="section-head">
        <div>
          <span className="eyebrow"><UserRound size={16} /> Account &amp; security</span>
          <h2>Member Profile</h2>
        </div>
        <button type="button" className="secondary-btn" onClick={onLogout}><LogOut size={17} /> Sign Out</button>
      </div>

      <div className="profile-sections">
        {/* Personal & Banking Information */}
        <form className="panel" onSubmit={saveProfile}>
          <div className="profile-header-card">
            <div className="avatar-badge">
              {form.profile_picture ? (
                <img src={form.profile_picture} alt={displayName} />
              ) : (
                <span>{initials}</span>
              )}
            </div>
            <div>
              <h3>{displayName}</h3>
              <p className="muted">{profile.email}</p>
              <div className="profile-badges">
                <span className={`status ${profile.role === 'admin' ? 'approved' : 'manual-approval'}`}>
                  {profile.role === 'admin' ? 'Bank Officer (ADMIN)' : 'Member (USER)'}
                </span>
                {profile.created_at && (
                  <span className="muted">Joined {new Date(profile.created_at).toLocaleDateString()}</span>
                )}
              </div>
            </div>
          </div>

          <h3 className="panel-heading"><UserRound size={17} /> Personal Information</h3>
          <div className="form-two-col">
            <div>
              <label htmlFor="prof-name">Full Name</label>
              <input
                id="prof-name"
                type="text"
                value={form.full_name}
                onChange={(e) => setForm((f) => ({ ...f, full_name: e.target.value }))}
                required
              />
            </div>
            <div>
              <label htmlFor="prof-age">Age</label>
              <input
                id="prof-age"
                type="number"
                min="18"
                max="100"
                value={form.age}
                onChange={(e) => setForm((f) => ({ ...f, age: e.target.value }))}
                placeholder="18–100"
              />
            </div>
            <div>
              <label htmlFor="prof-dob">Date of Birth</label>
              <input
                id="prof-dob"
                type="date"
                value={form.date_of_birth}
                onChange={(e) => setForm((f) => ({ ...f, date_of_birth: e.target.value }))}
              />
            </div>
            <div>
              <label htmlFor="prof-pic">Profile Picture URL (optional)</label>
              <input
                id="prof-pic"
                type="text"
                value={form.profile_picture}
                onChange={(e) => setForm((f) => ({ ...f, profile_picture: e.target.value }))}
                placeholder="https://... or upload below"
              />
            </div>
          </div>

          <div className="avatar-upload-row">
            <label className="table-action-btn upload-label">
              <Camera size={15} /> Upload Photo
              <input type="file" accept="image/png,image/jpeg,image/webp" onChange={handleAvatarFile} hidden />
            </label>
            {form.profile_picture && (
              <button type="button" className="table-action-btn" onClick={() => setForm((f) => ({ ...f, profile_picture: '' }))}>
                Remove Photo
              </button>
            )}
          </div>

          <div className="email-display-row">
            <div>
              <span className="muted">Registered Email Address</span>
              <strong>{profile.email}</strong>
              {profile.pending_email && <small className="muted">Pending verification: {profile.pending_email}</small>}
            </div>
            <button type="button" className="table-action-btn" onClick={() => setShowEmailChange((v) => !v)}>
              <Mail size={14} /> {showEmailChange ? 'Hide Email Change' : 'Change Email'}
            </button>
          </div>

          <hr className="section-divider" />

          <h3 className="panel-heading"><Building2 size={17} /> Banking Information</h3>
          <p className="muted security-note">Store only your bank name and account holder name. Never enter banking passwords, PINs, CVVs, or card numbers.</p>
          <div className="form-two-col">
            <div>
              <label htmlFor="prof-bank">Bank Name</label>
              <input
                id="prof-bank"
                type="text"
                value={form.bank_name}
                onChange={(e) => setForm((f) => ({ ...f, bank_name: e.target.value }))}
                placeholder="e.g., State Bank of India, HDFC Bank"
              />
            </div>
            <div>
              <label htmlFor="prof-holder">Account Holder Name (optional)</label>
              <input
                id="prof-holder"
                type="text"
                value={form.account_holder_name}
                onChange={(e) => setForm((f) => ({ ...f, account_holder_name: e.target.value }))}
                placeholder="Name on bank account"
              />
            </div>
          </div>

          {profileError && <div className="error"><XCircle size={16} /> {profileError}</div>}
          {profileMsg && <div className="success-banner"><CheckCircle2 size={16} /> <span>{profileMsg}</span></div>}

          <div className="profile-save-row">
            <button type="submit" className="primary-btn" disabled={savingProfile}>
              {savingProfile ? <span className="spinner" /> : 'Save Changes'}
            </button>
          </div>
        </form>

        {/* Verified Email Change Panel */}
        {showEmailChange && (
          <div className="panel">
            <h3 className="panel-heading"><Mail size={17} /> Verified Email Change</h3>
            <div className="analytics-grid">
              <form onSubmit={submitEmailChangeRequest}>
                <label htmlFor="new-email">New Email Address</label>
                <input
                  id="new-email"
                  type="email"
                  value={emailChangeForm.new_email}
                  onChange={(e) => setEmailChangeForm((f) => ({ ...f, new_email: e.target.value }))}
                  placeholder="new.email@example.com"
                  required
                />
                <label htmlFor="email-cur-pw">Current Password</label>
                <PasswordInput
                  id="email-cur-pw"
                  value={emailChangeForm.current_password}
                  onChange={(e) => setEmailChangeForm((f) => ({ ...f, current_password: e.target.value }))}
                  placeholder="Confirm current password"
                />
                <div className="profile-save-row">
                  <button type="submit" className="secondary-btn" disabled={savingEmail}>Request Verification</button>
                </div>
              </form>
              <form onSubmit={submitVerifyEmailToken}>
                <label htmlFor="email-token">Verification Token</label>
                <input
                  id="email-token"
                  type="text"
                  value={emailChangeForm.token}
                  onChange={(e) => setEmailChangeForm((f) => ({ ...f, token: e.target.value }))}
                  placeholder="Paste verification token"
                  required
                />
                <div className="profile-save-row">
                  <button type="submit" className="primary-btn" disabled={savingEmail}>Verify &amp; Update Email</button>
                </div>
              </form>
            </div>
            {emailError && <div className="error"><XCircle size={16} /> {emailError}</div>}
            {emailMsg && <div className="notice-banner"><span>{emailMsg}</span></div>}
          </div>
        )}

        {/* Account Security & Permissions */}
        <div className="analytics-grid">
          <form className="panel" onSubmit={submitChangePassword}>
            <h3 className="panel-heading"><KeyRound size={17} /> Account Security</h3>
            <label htmlFor="cur-pw">Current Password</label>
            <PasswordInput
              id="cur-pw"
              value={pwForm.current_password}
              onChange={(e) => setPwForm((f) => ({ ...f, current_password: e.target.value }))}
              placeholder="Enter current password"
            />
            <label htmlFor="new-pw">New Password</label>
            <PasswordInput
              id="new-pw"
              value={pwForm.new_password}
              onChange={(e) => setPwForm((f) => ({ ...f, new_password: e.target.value }))}
              placeholder="Min 8 chars, upper, lower, number, symbol"
              autoComplete="new-password"
            />
            <label htmlFor="conf-pw">Confirm New Password</label>
            <PasswordInput
              id="conf-pw"
              value={pwForm.confirm_password}
              onChange={(e) => setPwForm((f) => ({ ...f, confirm_password: e.target.value }))}
              placeholder="Re-enter new password"
              autoComplete="new-password"
            />
            {pwError && <div className="error"><XCircle size={16} /> {pwError}</div>}
            {pwMsg && <div className="success-banner"><CheckCircle2 size={16} /> <span>{pwMsg}</span></div>}
            <div className="security-actions-row">
              <button type="submit" className="primary-btn" disabled={savingPw}>
                {savingPw ? <span className="spinner" /> : 'Change Password'}
              </button>
              <button type="button" className="ghost-btn" onClick={onForgotPassword}>Forgot Password</button>
              <button type="button" className="ghost-btn" onClick={onResetPassword}>Reset Token</button>
            </div>
          </form>

          <div className="panel">
            <h3 className="panel-heading"><ShieldCheck size={17} /> Role &amp; Access Permissions</h3>
            <div className="profile-list">
              <div><span>Account Role</span><strong>{profile.role === 'admin' ? 'Bank Officer (ADMIN)' : 'Member (USER)'}</strong></div>
              <div><span>Session Protection</span><strong>Database-backed HTTP-only cookie + CSRF</strong></div>
            </div>
            <ul className="clean-list">
              {profile.role === 'admin' ? (
                <>
                  <li><ShieldCheck size={16} /> Monitor and review all member loan applications.</li>
                  <li><Table2 size={16} /> Manage registered member accounts and high-risk alerts.</li>
                  <li><BarChart3 size={16} /> Analyze approval trends and ML model insights.</li>
                </>
              ) : (
                <>
                  <li><PieChart size={16} /> Submit loan applications and live what-if simulations.</li>
                  <li><Clock3 size={16} /> Manage your own application history (view, edit, archive).</li>
                  <li><Bot size={16} /> Use the AI Loan Assistant for personalized guidance.</li>
                </>
              )}
            </ul>
          </div>
        </div>

        {/* Optional Account Recovery Questions */}
        {profile.role === 'user' && (
          <div className="panel">
            <div className="panel-title-row">
              <h3 className="panel-heading"><HelpCircle size={17} /> Optional Account Recovery Questions</h3>
              <span className={`status ${configuredQuestions.length >= 3 ? 'approved' : 'manual-approval'}`}>
                {configuredQuestions.length >= 3 ? `${configuredQuestions.length} Configured` : 'Not Configured'}
              </span>
            </div>
            <p className="muted security-note">
              Configure at least 3 recovery questions as a secondary security check. Saved answers are salted &amp; hashed and are never displayed again. Email reset remains the primary recovery method.
            </p>

            <div className="analytics-grid">
              <form onSubmit={saveRecoveryQuestions}>
                {recoverySlots.map((slot, idx) => (
                  <div className="recovery-slot" key={`slot-${idx}`}>
                    <label>Question {idx + 1}</label>
                    <select
                      value={slot.question_key}
                      onChange={(e) => {
                        const val = e.target.value;
                        setRecoverySlots((items) => items.map((it, i) => (i === idx ? { ...it, question_key: val } : it)));
                      }}
                    >
                      {catalog.map((q) => (
                        <option key={q.key} value={q.key}>{q.text}</option>
                      ))}
                    </select>
                    <input
                      type="password"
                      value={slot.answer}
                      onChange={(e) => {
                        const val = e.target.value;
                        setRecoverySlots((items) => items.map((it, i) => (i === idx ? { ...it, answer: val } : it)));
                      }}
                      placeholder={configuredQuestions.length >= 3 ? 'Enter new answer to update' : 'Enter answer (stored hashed)'}
                      required
                    />
                  </div>
                ))}

                {recoverySlots.length < catalog.length && (
                  <button
                    type="button"
                    className="table-action-btn"
                    onClick={() => {
                      const used = new Set(recoverySlots.map((s) => s.question_key));
                      const nextQ = catalog.find((q) => !used.has(q.key));
                      if (nextQ) setRecoverySlots((items) => [...items, { question_key: nextQ.key, answer: '' }]);
                    }}
                  >
                    + Add Question
                  </button>
                )}

                <label htmlFor="rec-cur-pw">Confirm Current Password</label>
                <PasswordInput
                  id="rec-cur-pw"
                  value={recoveryPassword}
                  onChange={(e) => setRecoveryPassword(e.target.value)}
                  placeholder="Required to save recovery questions"
                />

                {recoveryError && <div className="error"><XCircle size={16} /> {recoveryError}</div>}
                {recoveryMsg && <div className="success-banner"><CheckCircle2 size={16} /> <span>{recoveryMsg}</span></div>}

                <div className="profile-save-row">
                  <button type="submit" className="primary-btn" disabled={savingRecovery}>
                    {savingRecovery ? <span className="spinner" /> : 'Save Recovery Questions'}
                  </button>
                </div>
              </form>

              <div>
                <h4>Verify Saved Recovery Answers</h4>
                <p className="muted security-note">Test your configured answers (protected by attempt limits and temporary lockout).</p>
                {configuredQuestions.length < 3 ? (
                  <p className="muted">Save at least 3 recovery questions first to enable verification.</p>
                ) : (
                  <form onSubmit={testVerifyRecovery}>
                    {configuredQuestions.map((q) => (
                      <div key={q.question_key}>
                        <label>{q.question_text}</label>
                        <input
                          type="password"
                          value={verifyAnswers[q.question_key] || ''}
                          onChange={(e) => setVerifyAnswers((a) => ({ ...a, [q.question_key]: e.target.value }))}
                          placeholder="Enter your saved answer"
                          required
                        />
                      </div>
                    ))}
                    {verifyError && <div className="error"><XCircle size={16} /> {verifyError}</div>}
                    {verifyMsg && <div className="success-banner"><CheckCircle2 size={16} /> <span>{verifyMsg}</span></div>}
                    <div className="profile-save-row">
                      <button type="submit" className="secondary-btn" disabled={verifyingRecovery}>
                        {verifyingRecovery ? <span className="spinner dark" /> : 'Verify Answers'}
                      </button>
                    </div>
                  </form>
                )}
              </div>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}

function Chatbot() {
  const [open, setOpen] = useState(false);
  const [message, setMessage] = useState('');
  const [messages, setMessages] = useState([
    {
      from: 'bot',
      text: 'Hi, I am your live loan assistant. Ask me about loans, banking, EMI, DTI, credit score, interest rates, or your latest application.',
    },
  ]);
  const [loading, setLoading] = useState(false);

  async function send(quickMessage = '') {
    const outgoing = quickMessage || message;
    if (!outgoing.trim()) return;
    setMessages((items) => [...items, { from: 'user', text: outgoing }]);
    setMessage('');
    setLoading(true);
    try {
      const data = await api('/api/chat', { method: 'POST', body: JSON.stringify({ message: outgoing }) });
      setMessages((items) => [...items, { from: 'bot', text: data.reply || data.response }]);
    } catch (err) {
      setMessages((items) => [...items, { from: 'bot', text: err.message }]);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="chatbot">
      {open && (
        <div className="chat-window">
          <div className="chat-head"><span><Bot size={18} /> Loan Assistant</span><button onClick={() => setOpen(false)}><X size={18} /></button></div>
          <div className="chat-body">
            <div className="quick-chat">
              {['Why rejected?', 'What is EMI?', 'How to improve eligibility?', 'Home loan vs personal loan'].map((item) => (
                <button key={item} onClick={() => send(item)}>{item}</button>
              ))}
            </div>
            {messages.map((item, index) => <div className={`bubble ${item.from}`} key={`${item.from}-${index}`}>{item.text}</div>)}
            {loading && <div className="bubble bot">Typing...</div>}
          </div>
          <div className="chat-input">
            <input value={message} onChange={(event) => setMessage(event.target.value)} onKeyDown={(event) => event.key === 'Enter' && send()} placeholder="Ask about EMI, DTI, home loans, credit score..." />
            <button type="button" onClick={() => send()} aria-label="Send message"><ArrowRight size={18} /></button>
          </div>
        </div>
      )}
      <button className="chat-fab" onClick={() => setOpen((value) => !value)} aria-label="Open chat"><MessageCircle /></button>
    </div>
  );
}

function Admin({ currentUser }) {
  const [stats, setStats] = useState(null);
  const [users, setUsers] = useState([]);
  const [error, setError] = useState('');
  const [actionMsg, setActionMsg] = useState('');
  const [actionError, setActionError] = useState('');
  const [reviewingLoan, setReviewingLoan] = useState(null);
  const [reviewStatus, setReviewStatus] = useState('Approved');
  const [reviewNotes, setReviewNotes] = useState('');
  const [savingReview, setSavingReview] = useState(false);
  const [cascadePromptUser, setCascadePromptUser] = useState(null);

  async function loadAdminData() {
    const [statsData, usersData] = await Promise.all([
      api('/api/admin/stats'),
      api('/api/admin/users'),
    ]);
    setStats(statsData);
    setUsers(usersData.users || []);
  }

  useEffect(() => {
    loadAdminData().catch((err) => setError(err.message));
  }, []);

  function openReviewModal(loan) {
    setActionError('');
    setActionMsg('');
    setReviewingLoan(loan);
    setReviewStatus(['Approved', 'Manual Approval', 'Rejected'].includes(loan.status) ? loan.status : 'Manual Approval');
    setReviewNotes(loan.review_notes || '');
  }

  async function saveLoanReview(event) {
    event.preventDefault();
    if (!reviewingLoan) return;
    setSavingReview(true);
    setActionError('');
    try {
      await api(`/api/loans/${reviewingLoan.id}`, {
        method: 'PATCH',
        body: JSON.stringify({ status: reviewStatus, review_notes: reviewNotes }),
      });
      setReviewingLoan(null);
      setActionMsg(`Application #${reviewingLoan.id} updated to ${reviewStatus}.`);
      await loadAdminData();
    } catch (err) {
      setActionError(err.message);
    } finally {
      setSavingReview(false);
    }
  }

  async function deleteOrArchiveLoan(loanId, hard = false) {
    setActionError('');
    setActionMsg('');
    try {
      await api(`/api/loans/${loanId}${hard ? '?hard=true' : ''}`, { method: 'DELETE' });
      setReviewingLoan(null);
      setActionMsg(hard ? `Application #${loanId} permanently deleted.` : `Application #${loanId} archived.`);
      await loadAdminData();
    } catch (err) {
      setActionError(err.message);
    }
  }

  async function restoreLoan(loanId) {
    setActionError('');
    setActionMsg('');
    try {
      await api(`/api/loans/${loanId}/restore`, { method: 'PATCH', body: '{}' });
      setActionMsg(`Application #${loanId} restored.`);
      await loadAdminData();
    } catch (err) {
      setActionError(err.message);
    }
  }

  async function deleteUserAccount(targetUser, cascade = false) {
    setActionError('');
    setActionMsg('');
    setCascadePromptUser(null);
    try {
      await api(`/api/admin/users/${targetUser.id}${cascade ? '?cascade=true' : ''}`, { method: 'DELETE' });
      setActionMsg(`User ${targetUser.email} deleted.`);
      await loadAdminData();
    } catch (err) {
      if (err.status === 409 && !cascade) {
        setCascadePromptUser(targetUser);
      } else {
        setActionError(err.message);
      }
    }
  }

  if (error) return <section className="panel empty-state"><h2>{error}</h2><p>Sign in with an administrator account to access portfolio controls.</p></section>;
  if (!stats) return <section className="panel empty-state"><span className="spinner dark" /></section>;

  const data = { labels: ['Approved', 'Manual Approval', 'Rejected'], datasets: [{ data: [stats.approved, stats.risky, stats.rejected], backgroundColor: ['#16a34a', '#f59e0b', '#ef4444'], borderWidth: 0 }] };
  const incomeData = {
    labels: stats.income_groups.map((item) => item.group),
    datasets: [{ label: 'Rejected applications', data: stats.income_groups.map((item) => item.rejected), backgroundColor: '#ef4444', borderRadius: 8 }],
  };
  const factorData = {
    labels: stats.factor_impact.map((item) => item.factor),
    datasets: [{ label: 'Affected applications', data: stats.factor_impact.map((item) => item.count), backgroundColor: '#2563eb', borderRadius: 8 }],
  };

  const archivedApps = stats.archived_applications || [];

  return (
    <section className="dashboard">
      <div className="section-head"><div><span className="eyebrow"><ShieldCheck size={16} /> Admin console</span><h2>Portfolio overview</h2></div></div>
      {actionError && <div className="error"><XCircle size={16} /> {actionError}</div>}
      {actionMsg && <div className="notice-banner"><span>{actionMsg}</span></div>}

      <div className="stat-grid">
        <Stat icon={UserRound} label="Users" value={stats.total_users} />
        <Stat icon={CircleDollarSign} label="Applications" value={stats.total_applications} />
        <Stat icon={ShieldAlert} label="Manual Approval" value={stats.risky} tone="amber" />
        <Stat icon={XCircle} label="Rejected" value={stats.rejected} tone="red" />
      </div>
      <div className="analytics-grid">
        <div className="panel">
          <h3>Approval vs rejection</h3>
          <div className="chart-box chart-box-donut">
            <Doughnut data={data} options={{ responsive: true, maintainAspectRatio: false, cutout: '70%', plugins: { legend: { position: 'bottom' } } }} />
          </div>
        </div>
        <div className="panel">
          <h3>Rejected income groups</h3>
          <div className="chart-box">
            <Bar data={incomeData} options={{ responsive: true, maintainAspectRatio: false }} />
          </div>
        </div>
        <div className="panel">
          <h3>Factor impact</h3>
          <div className="chart-box">
            <Bar data={factorData} options={{ responsive: true, maintainAspectRatio: false, indexAxis: 'y' }} />
          </div>
        </div>
        <div className="panel"><h3>High-risk users list</h3><div className="table-list">{stats.high_risk.length === 0 && <p className="muted">No high-risk applications yet.</p>}{stats.high_risk.map((loan) => <LoanRow key={loan.id} loan={loan} />)}</div></div>
      </div>

      <div className="panel">
        <div className="panel-title-row">
          <h3>All loan applications</h3>
          <span className="muted">{stats.applications.length} active</span>
        </div>
        {stats.applications.length === 0 ? (
          <p className="muted">No active loan applications yet.</p>
        ) : (
          <div className="admin-table">
            <div className="admin-row admin-actions-row header"><span>User ID</span><span>Email</span><span>Income</span><span>Loan</span><span>Result</span><span>Risk</span><span>Actions</span></div>
            {stats.applications.map((loan) => (
              <div className="admin-row admin-actions-row" key={loan.id}>
                <span data-label="User ID">#{loan.user_id}</span>
                <span data-label="Email" className="cell-email">{loan.user_email}</span>
                <span data-label="Income">{currency(loan.income)}</span>
                <span data-label="Loan">{currency(loan.loan_amount)}</span>
                <span data-label="Result"><span className={`status ${(loan.status || '').toLowerCase().replace(/\s+/g, '-')}`}>{loan.status}</span></span>
                <span data-label="Risk">{loan.risk_score}</span>
                <span data-label="Actions" className="row-actions">
                  <button type="button" className="table-action-btn" onClick={() => openReviewModal(loan)}><Edit3 size={14} /> Review</button>
                  <button type="button" className="table-action-btn danger" onClick={() => deleteOrArchiveLoan(loan.id, false)} title="Archive application"><Trash2 size={14} /></button>
                </span>
              </div>
            ))}
          </div>
        )}
      </div>

      {archivedApps.length > 0 && (
        <div className="panel">
          <div className="panel-title-row">
            <h3>Archived applications</h3>
            <span className="muted">{archivedApps.length} archived</span>
          </div>
          <div className="admin-table">
            <div className="admin-row admin-actions-row header"><span>App ID</span><span>Email</span><span>Income</span><span>Loan</span><span>Result</span><span>Risk</span><span>Actions</span></div>
            {archivedApps.map((loan) => (
              <div className="admin-row admin-actions-row" key={`arch-${loan.id}`}>
                <span data-label="App ID">#{loan.id}</span>
                <span data-label="Email" className="cell-email">{loan.user_email}</span>
                <span data-label="Income">{currency(loan.income)}</span>
                <span data-label="Loan">{currency(loan.loan_amount)}</span>
                <span data-label="Result"><span className={`status ${(loan.status || '').toLowerCase().replace(/\s+/g, '-')}`}>{loan.status}</span></span>
                <span data-label="Risk">{loan.risk_score}</span>
                <span data-label="Actions" className="row-actions">
                  <button type="button" className="table-action-btn" onClick={() => restoreLoan(loan.id)}><RotateCcw size={14} /> Restore</button>
                  <button type="button" className="table-action-btn danger" onClick={() => deleteOrArchiveLoan(loan.id, true)} title="Delete permanently"><Trash2 size={14} /> Purge</button>
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="panel">
        <div className="panel-title-row">
          <h3 className="panel-heading"><Users size={17} /> Registered Users</h3>
          <span className="muted">{users.length} accounts</span>
        </div>
        {cascadePromptUser && (
          <div className="warning-banner cascade-prompt">
            <span><strong>{cascadePromptUser.email}</strong> has linked loan records. Permanently delete this user and all their loans?</span>
            <div className="row-actions">
              <button type="button" className="table-action-btn danger" onClick={() => deleteUserAccount(cascadePromptUser, true)}>Delete User &amp; Loans</button>
              <button type="button" className="table-action-btn" onClick={() => setCascadePromptUser(null)}>Cancel</button>
            </div>
          </div>
        )}
        <div className="admin-table">
          <div className="admin-row users-row header"><span>ID</span><span>Name</span><span>Email</span><span>Role</span><span>Bank / Age</span><span>Loans</span><span>Actions</span></div>
          {users.map((u) => (
            <div className="admin-row users-row" key={u.id}>
              <span data-label="ID">#{u.id}</span>
              <span data-label="Name">{u.full_name || u.name}</span>
              <span data-label="Email" className="cell-email">{u.email}</span>
              <span data-label="Role"><span className={`status ${u.role === 'admin' ? 'approved' : 'manual-approval'}`}>{u.role}</span></span>
              <span data-label="Bank / Age">{u.bank_name || '—'}{u.age ? ` · ${u.age}y` : ''}</span>
              <span data-label="Loans">{u.active_loans_count} active / {u.total_loans_count} total</span>
              <span data-label="Actions" className="row-actions">
                {currentUser?.id === u.id ? (
                  <span className="muted">Current</span>
                ) : (
                  <button type="button" className="table-action-btn danger" onClick={() => deleteUserAccount(u, false)}>
                    <Trash2 size={14} /> Delete
                  </button>
                )}
              </span>
            </div>
          ))}
        </div>
      </div>

      <div className="analytics-grid">
        <div className="panel">
          <h3>Suspicious entries</h3>
          <div className="table-list">
            {stats.high_risk.filter((loan) => loan.fraud_flags.length).length === 0 && <p className="muted">No fraud flags detected.</p>}
            {stats.high_risk.filter((loan) => loan.fraud_flags.length).map((loan) => (
              <div className="fraud-row" key={`fraud-${loan.id}`}>
                <strong>{loan.user_email}</strong>
                <span>{loan.fraud_flags.join(', ')}</span>
              </div>
            ))}
          </div>
        </div>
        <div className="panel">
          <h3>Duplicate users</h3>
          <div className="table-list">
            {stats.duplicate_users.length === 0 && <p className="muted">No duplicate email accounts detected.</p>}
            {stats.duplicate_users.map((item) => <div className="fraud-row" key={item.email}><strong>{item.email}</strong><span>{item.count} accounts</span></div>)}
          </div>
        </div>
      </div>

      {reviewingLoan && (
        <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Review loan application">
          <div className="modal-card">
            <div className="modal-head">
              <h3>Review Application #{reviewingLoan.id}</h3>
              <button type="button" className="icon-btn" onClick={() => setReviewingLoan(null)} aria-label="Close"><X size={18} /></button>
            </div>
            <div className="review-summary">
              <div><span>Applicant</span><strong>{reviewingLoan.user_name} ({reviewingLoan.user_email})</strong></div>
              <div><span>Loan Amount</span><strong>{currency(reviewingLoan.loan_amount)} · {reviewingLoan.loan_type}</strong></div>
              <div><span>Income / Credit</span><strong>{currency(reviewingLoan.income)}/mo · Score {reviewingLoan.credit_score}</strong></div>
              <div><span>Risk / DTI</span><strong>{reviewingLoan.risk_score}/100 · {formatPercent(reviewingLoan.metrics?.dti_ratio)} DTI</strong></div>
            </div>
            {reviewingLoan.fraud_flags?.length > 0 && (
              <div className="warning-banner">Flags: {reviewingLoan.fraud_flags.join('; ')}</div>
            )}
            <form onSubmit={saveLoanReview}>
              <label>Underwriting Decision</label>
              <select value={reviewStatus} onChange={(e) => setReviewStatus(e.target.value)}>
                <option value="Approved">Approved</option>
                <option value="Manual Approval">Manual Approval</option>
                <option value="Rejected">Rejected</option>
              </select>
              <label>Officer Review Notes</label>
              <textarea rows={3} value={reviewNotes} onChange={(e) => setReviewNotes(e.target.value)} placeholder="Add decision rationale or verification notes..." />
              <div className="modal-actions">
                <button type="button" className="table-action-btn danger" onClick={() => deleteOrArchiveLoan(reviewingLoan.id, true)}>Delete Permanently</button>
                <div className="row-actions">
                  <button type="button" className="secondary-btn" onClick={() => setReviewingLoan(null)}>Cancel</button>
                  <button type="submit" className="primary-btn" disabled={savingReview}>{savingReview ? <span className="spinner" /> : 'Save Decision'}</button>
                </div>
              </div>
            </form>
          </div>
        </div>
      )}
    </section>
  );
}

function InsightMetricCard({ icon: Icon, label, value, tone }) {
  return (
    <article className={`stat-card ${tone || ''}`}>
      <Icon size={20} />
      <span>{label}</span>
      <strong>{value}</strong>
    </article>
  );
}

function ModelInsights() {
  const [insights, setInsights] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    api('/api/model-insights')
      .then(setInsights)
      .catch((err) => setError(err.message));
  }, []);

  if (error) {
    return (
      <section className="panel empty-state">
        <h2>Model Performance &amp; Evaluation</h2>
        <p>{error}</p>
      </section>
    );
  }

  if (!insights) {
    return <section className="panel empty-state"><span className="spinner" /></section>;
  }

  const matrix = Array.isArray(insights.confusion_matrix) ? insights.confusion_matrix : [];
  const summaryCards = [
    [BarChart3, 'Accuracy', formatPercent((insights.accuracy || 0) * 100), 'green'],
    [ShieldCheck, 'F1 Score', formatPercent((insights.f1_score || 0) * 100), 'amber'],
    [TrendingUp, 'ROC AUC', formatPercent((insights.roc_auc || 0) * 100), ''],
    [PieChart, 'Precision', formatPercent((insights.precision || 0) * 100), ''],
    [CheckCircle2, 'Recall', formatPercent((insights.recall || 0) * 100), ''],
  ];

  return (
    <section className="dashboard">
      <div className="section-head">
        <div>
          <span className="eyebrow"><BarChart3 size={16} /> Admin insights</span>
          <h2>Model Performance &amp; Evaluation</h2>
        </div>
      </div>

      <div className="stat-grid">
        {summaryCards.map(([Icon, label, value, tone]) => (
          <InsightMetricCard key={label} icon={Icon} label={label} value={value} tone={tone} />
        ))}
      </div>

      <div className="analytics-grid">
        <div className="panel insights-panel">
          <h3>Confusion Matrix</h3>
          {insights.image_url ? (
            <img className="insights-image" src={resolveAssetUrl(insights.image_url)} alt="Confusion matrix heatmap" />
          ) : (
            <p className="muted">Confusion matrix image is not available yet.</p>
          )}
        </div>

        <div className="panel insights-panel">
          <h3>Confusion Matrix Values</h3>
          {matrix.length ? (
            <div className="matrix-grid">
              {matrix.flatMap((row, rowIndex) =>
                row.map((value, columnIndex) => (
                  <div className="matrix-cell" key={`${rowIndex}-${columnIndex}`}>
                    <span>{rowIndex === 0 ? 'Actual Rejected' : 'Actual Approved'}</span>
                    <strong>{value}</strong>
                    <small>{columnIndex === 0 ? 'Predicted Rejected' : 'Predicted Approved'}</small>
                  </div>
                ))
              )}
            </div>
          ) : (
            <p className="muted">Confusion matrix values are not available yet.</p>
          )}
        </div>
      </div>
    </section>
  );
}

createRoot(document.getElementById('root')).render(
  <ErrorBoundary>
    <App />
  </ErrorBoundary>
);
