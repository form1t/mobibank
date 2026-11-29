/* MobiBank — фронтенд на JWT. Все данные приходят с API, страницы только отрисовывают. */
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const page = $('.content')?.dataset.page;
const TOKEN_KEY = 'mb_token';
const token = () => localStorage.getItem(TOKEN_KEY);

function esc(value) {
    return String(value ?? '').replace(/[&<>"']/g, (ch) => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[ch]));
}
function money(value, currency = '₽') {
    const text = new Intl.NumberFormat('ru-RU', {
        minimumFractionDigits: 2, maximumFractionDigits: 2
    }).format(Number(value || 0));
    return currency ? `${text} ${currency}` : text;
}
function fmtDate(iso) {
    if (!iso) return '—';
    const date = new Date(iso.endsWith('Z') ? iso : iso + 'Z');
    return date.toLocaleString('ru-RU', {
        day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'
    });
}
function typeLabel(type) {
    return { deposit: 'Пополнение', withdraw: 'Снятие', transfer: 'Перевод' }[type] || type;
}
let toastTimer;
function toast(message, kind = 'ok') {
    const box = $('#toast');
    if (!box) return;
    box.textContent = message;
    box.className = `toast show${kind === 'error' ? ' error' : ''}`;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => box.classList.remove('show'), 3200);
}
function setError(message) {
    const box = $('#error');
    if (!box) return;
    box.textContent = message;
    box.classList.remove('hidden');
}
function clearError() { $('#error')?.classList.add('hidden'); }
function fail(error) {
    setError(error.message || 'Ошибка запроса');
    toast(error.message || 'Ошибка запроса', 'error');
}

async function api(path, { method = 'GET', body, auth = true } = {}) {
    const headers = {};
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    if (auth && token()) headers['Authorization'] = `Bearer ${token()}`;
    let response;
    try {
        response = await fetch(path, {
            method, headers, body: body === undefined ? undefined : JSON.stringify(body)
        });
    } catch {
        throw new Error('Нет связи с сервером');
    }
    let data = null;
    try { data = await response.json(); } catch { /* пустой ответ */ }
    if (response.status === 401 && auth) {
        localStorage.removeItem(TOKEN_KEY);
        if (page !== 'login') location.replace('/login');
        throw new Error('Сессия истекла, войдите снова');
    }
    if (!response.ok) throw new Error(data?.detail || `Ошибка ${response.status}`);
    return data;
}

function setupTheme() {
    if (localStorage.getItem('mb_theme') === 'light') document.body.classList.add('light');
    $('#themeToggle')?.addEventListener('click', () => {
        const light = document.body.classList.toggle('light');
        localStorage.setItem('mb_theme', light ? 'light' : 'dark');
    });
}
function setupNav() {
    const key = {
        deposit: 'accounts', withdraw: 'accounts', transfer: 'accounts',
        credit_apply: 'credits', credit_detail: 'credits'
    }[page] || page;
    $(`[data-nav="${key}"]`)?.classList.add('active');
}
function setupEye(buttonId) {
    $(`#${buttonId}`)?.addEventListener('click', (event) => {
        const input = event.currentTarget.parentElement.querySelector('input');
        const show = input.type === 'password';
        input.type = show ? 'text' : 'password';
        event.currentTarget.textContent = show ? '◌' : '◉';
        const label = show ? 'Скрыть пароль' : 'Показать пароль';
        event.currentTarget.setAttribute('aria-label', label);
        event.currentTarget.title = label;
    });
}

function accountRow(account) {
    return `<div class="row clickable" data-account="${account.id}">
        <div class="row-icon">▤</div>
        <div class="row-main"><b>${esc(account.account_number)}</b>
            <small>${esc(account.currency)} · ${esc(account.status)} · с ${fmtDate(account.created_at)}</small></div>
        <div class="row-amount">${money(account.balance, account.currency)}</div>
    </div>`;
}
function transactionRow(item) {
    const plus = item.type === 'deposit';
    return `<div class="row">
        <div class="row-icon ${plus ? 'income' : 'outcome'}">${plus ? '↓' : item.type === 'withdraw' ? '↑' : '↗'}</div>
        <div class="row-main"><b>${typeLabel(item.type)}</b>
            <small>${fmtDate(item.created_at)}${item.description ? ' · ' + esc(item.description) : ''}</small></div>
        <div class="row-amount ${plus ? 'plus' : 'minus'}">${plus ? '+' : '−'}${money(item.amount)}</div>
    </div>`;
}
function creditRow(credit) {
    const active = credit.status === 'active';
    return `<a class="row clickable" href="/app/credits/${credit.id}">
        <div class="row-icon">％</div>
        <div class="row-main"><b>Кредит №${credit.id}</b>
            <small>${money(credit.amount)} · ${credit.term_months} мес. · ${esc(credit.interest_rate)}% ·
                <span class="pill ${credit.status}">${active ? 'активен' : 'погашен'}</span></small></div>
        <div class="row-amount"><small>Остаток</small><br>${money(credit.remaining)}</div>
    </a>`;
}
function fillAccounts(select, accounts) {
    select.innerHTML = accounts.map((a) =>
        `<option value="${a.id}">${esc(a.account_number)} — ${money(a.balance, a.currency)}</option>`
    ).join('');
}
function empty(text) { return `<div class="empty">${esc(text)}</div>`; }

/* --- Вход и регистрация --- */
async function doLogin(email, password) {
    clearError();
    const result = await api('/auth/login', {
        method: 'POST', body: { email, password }, auth: false
    });
    localStorage.setItem(TOKEN_KEY, result.access_token);
    location.href = '/app/dashboard';
}
function initLogin() {
    setupEye('eye');
    $('#loginForm').addEventListener('submit', async (event) => {
        event.preventDefault();
        try {
            await doLogin($('#email').value.trim(), $('#password').value);
        } catch (error) { fail(error); }
    });
    $('#demoBtn').addEventListener('click', async () => {
        $('#email').value = 'demo@mobibank.ru';
        $('#password').value = 'Demo12345';
        try { await doLogin('demo@mobibank.ru', 'Demo12345'); }
        catch (error) { fail(error); }
    });
}
function initRegister() {
    setupEye('eye');
    setupEye('eyeConfirm');
    $('#registerForm').addEventListener('submit', async (event) => {
        event.preventDefault();
        const password = $('#password').value;
        if (password !== $('#confirm').value) return fail(new Error('Пароли не совпадают'));
        try {
            await api('/auth/register', {
                method: 'POST', auth: false,
                body: {
                    full_name: $('#fullName').value.trim(),
                    email: $('#email').value.trim(),
                    phone: $('#phone').value.trim(),
                    password
                }
            });
            await doLogin($('#email').value.trim(), password);
        } catch (error) { fail(error); }
    });
}

/* --- Главная --- */
async function initDashboard() {
    try {
        const [accounts, transactions, credits, profile] = await Promise.all([
            api('/accounts'), api('/transactions?limit=5'), api('/credits'), api('/users/me')
        ]);
        $('#greeting').textContent = `Здравствуйте, ${profile.full_name.split(' ')[0]}`;
        const total = accounts.reduce((sum, a) => sum + Number(a.balance), 0);
        $('#totalBalance').textContent = money(total, accounts[0]?.currency || 'RUB');
        $('#balanceNote').textContent = `на ${accounts.length} сч${accounts.length === 1 ? 'ёте' : 'етах'}`;
        $('#accountList').innerHTML = accounts.length
            ? accounts.map(accountRow).join('') : empty('Счетов пока нет');
        $('#recentList').innerHTML = transactions.length
            ? transactions.map(transactionRow).join('') : empty('Операций пока нет');
        const active = credits.find((c) => c.status === 'active');
        if (active) {
            $('#creditSummary').innerHTML = `<h2>Активный кредит</h2>
                <p class="muted small">№${active.id} · остаток ${money(active.remaining)} · платёж ${money(active.monthly_payment)}/мес.</p>
                <a class="primary wide" style="display:block;text-align:center" href="/app/credits/${active.id}">Открыть график</a>`;
            $('#creditSummary').classList.remove('hidden');
        }
    } catch (error) { fail(error); }
}

/* --- Счета --- */
async function initAccounts() {
    const list = $('#accountList');
    async function load() {
        const accounts = await api('/accounts');
        list.innerHTML = accounts.length ? accounts.map(accountRow).join('') : empty('Счетов пока нет. Откройте первый ниже.');
        $$('[data-account]', list).forEach((row) => row.addEventListener('click', () => {
            const account = accounts.find((a) => a.id === Number(row.dataset.account));
            $('#accountDetail').innerHTML = `<div class="list">
                <div class="row"><div class="row-main"><b>Номер счёта</b><small>${esc(account.account_number)}</small></div></div>
                <div class="row"><div class="row-main"><b>Баланс</b><small>${money(account.balance, account.currency)}</small></div></div>
                <div class="row"><div class="row-main"><b>Статус</b><small>${esc(account.status)}</small></div></div>
                <div class="row"><div class="row-main"><b>Открыт</b><small>${fmtDate(account.created_at)}</small></div></div>
            </div><a class="primary wide" style="display:block;text-align:center;margin-top:12px" href="/app/history?account_id=${account.id}">История счёта</a>`;
            $('#accountSheet').classList.remove('hidden');
        }));
    }
    try { await load(); } catch (error) { fail(error); }
    $$('[data-close]').forEach((el) => el.addEventListener('click', () => $('#accountSheet').classList.add('hidden')));
    $('#createAccountForm').addEventListener('submit', async (event) => {
        event.preventDefault();
        try {
            clearError();
            await api('/accounts', { method: 'POST', body: { currency: $('#currency').value } });
            toast('Счёт открыт');
            await load();
        } catch (error) { fail(error); }
    });
}

/* --- Пополнение / снятие / перевод --- */
async function initMoneyPage(kind) {
    const formId = kind === 'transfer' ? '#transferForm' : `#${kind}Form`;
    const select = $(kind === 'transfer' ? '#fromAccount' : '#accountId');
    try {
        const accounts = await api('/accounts');
        if (!accounts.length) return toast('Сначала откройте счёт', 'error');
        fillAccounts(select, accounts);
        const updateBalance = () => {
            const account = accounts.find((a) => a.id === Number(select.value));
            $('#accountBalance').textContent = account ? money(account.balance, account.currency) : '—';
        };
        select.addEventListener('change', updateBalance);
        updateBalance();
        $(formId).addEventListener('submit', async (event) => {
            event.preventDefault();
            try {
                clearError();
                const amount = Number($('#amount').value);
                if (kind === 'transfer') {
                    await api('/accounts/transfer', {
                        method: 'POST',
                        body: {
                            from_account_id: Number(select.value),
                            to_account_number: $('#toNumber').value.trim(),
                            amount,
                            description: $('#description').value.trim()
                        }
                    });
                    toast('Перевод выполнен');
                } else {
                    await api(`/accounts/${kind}`, {
                        method: 'POST', body: { account_id: Number(select.value), amount }
                    });
                    toast(kind === 'deposit' ? 'Счёт пополнен' : 'Средства сняты');
                }
                setTimeout(() => location.href = '/app/dashboard', 600);
            } catch (error) { fail(error); }
        });
    } catch (error) { fail(error); }
}
const initDeposit = () => initMoneyPage('deposit');
const initWithdraw = () => initMoneyPage('withdraw');
const initTransfer = () => initMoneyPage('transfer');

/* --- История --- */
function filterQuery() {
    const params = new URLSearchParams();
    const type = $('#type').value;
    const from = $('#dateFrom').value;
    const to = $('#dateTo').value;
    const min = $('#minAmount').value;
    const max = $('#maxAmount').value;
    if (type) params.set('type', type);
    if (from) params.set('date_from', from);
    if (to) params.set('date_to', to);
    if (min) params.set('min_amount', min);
    if (max) params.set('max_amount', max);
    return params;
}
async function initHistory() {
    const url = new URL(location.href);
    const accountId = url.searchParams.get('account_id');
    $('#type').value = url.searchParams.get('type') || '';
    $('#dateFrom').value = url.searchParams.get('date_from') || '';
    $('#dateTo').value = url.searchParams.get('date_to') || '';
    $('#minAmount').value = url.searchParams.get('min_amount') || '';
    $('#maxAmount').value = url.searchParams.get('max_amount') || '';
    async function load() {
        const params = filterQuery();
        const path = accountId ? `/transactions/${accountId}?${params}` : `/transactions?${params}`;
        const items = await api(path);
        $('#historyList').innerHTML = items.length
            ? items.map(transactionRow).join('') : empty('Операций по этим фильтрам нет');
    }
    try { await load(); } catch (error) { fail(error); }
    $('#filterForm').addEventListener('submit', async (event) => {
        event.preventDefault();
        const params = filterQuery();
        if (accountId) params.set('account_id', accountId);
        history.replaceState(null, '', `${location.pathname}?${params}`);
        try { await load(); } catch (error) { fail(error); }
    });
}

/* --- Кредиты --- */
async function initCredits() {
    try {
        const credits = await api('/credits');
        $('#creditList').innerHTML = credits.length
            ? credits.map(creditRow).join('') : empty('Кредитов пока нет. Оформите первый.');
    } catch (error) { fail(error); }
}

const RATES = { 3: 12, 6: 13.5, 12: 15, 24: 17, 36: 18.5, 60: 21 };
function rateFor(term) {
    return RATES[term] ?? 15 + Math.max(0, term - 12) * 0.1;
}
function annuity(amount, term) {
    const r = rateFor(term) / 1200;
    return r ? amount * r / (1 - Math.pow(1 + r, -term)) : amount / term;
}
async function initCreditApply() {
    try {
        const accounts = await api('/accounts');
        if (!accounts.length) return toast('Сначала откройте счёт', 'error');
        fillAccounts($('#accountId'), accounts);
        const recalc = () => {
            const term = Number($('#term').value);
            const amount = Number($('#amount').value);
            $('#monthlyPayment').textContent = money(annuity(amount, term));
            $('#calcNote').textContent = `${term} мес. · ставка ${rateFor(term)}% годовых · annuity`;
        };
        $('#amount').addEventListener('input', recalc);
        $('#term').addEventListener('change', recalc);
        recalc();
        $('#creditForm').addEventListener('submit', async (event) => {
            event.preventDefault();
            try {
                clearError();
                const credit = await api('/credits', {
                    method: 'POST',
                    body: {
                        amount: Number($('#amount').value),
                        term_months: Number($('#term').value),
                        account_id: Number($('#accountId').value)
                    }
                });
                toast('Кредит одобрен');
                location.href = `/app/credits/${credit.id}`;
            } catch (error) { fail(error); }
        });
    } catch (error) { fail(error); }
}

async function initCreditDetail() {
    const id = $('#creditRoot').dataset.id;
    async function load() {
        const credit = await api(`/credits/${id}`);
        $('#creditNumber').textContent = credit.id;
        $('#creditRemaining').textContent = money(credit.remaining);
        $('#creditInfo').innerHTML = `<div class="row"><div class="row-main"><b>Сумма кредита</b><small>${money(credit.amount)}</small></div></div>
            <div class="row"><div class="row-main"><b>Ставка</b><small>${credit.interest_rate}% годовых</small></div></div>
            <div class="row"><div class="row-main"><b>Срок</b><small>${credit.term_months} месяцев</small></div></div>
            <div class="row"><div class="row-main"><b>Платёж в месяц</b><small>${money(credit.monthly_payment)}</small></div></div>
            <div class="row"><div class="row-main"><b>Выдан</b><small>${fmtDate(credit.issued_at)}</small></div></div>
            <div class="row"><div class="row-main"><b>Статус</b><small><span class="pill ${credit.status}">${credit.status === 'active' ? 'активен' : 'погашен'}</span></small></div></div>`;
        $('#schedule').innerHTML = credit.schedule.map((row) => `<div class="schedule-row">
            <span>${row.number}</span>
            <div><b>${money(row.payment)}</b><small>${fmtDate(row.due_date)} · %% ${money(row.interest)}</small></div>
            <span>${money(row.remaining)}</span>
        </div>`).join('') || empty('График пуст');
        if (credit.status === 'repaid') {
            $('#repayCard').classList.add('hidden');
        }
    }
    try { await load(); } catch (error) { fail(error); }
    $('#repayForm').addEventListener('submit', async (event) => {
        event.preventDefault();
        try {
            clearError();
            const raw = $('#repayAmount').value;
            const body = raw ? { amount: Number(raw) } : {};
            await api(`/credits/${id}/repay`, { method: 'POST', body });
            toast('Платёж зачислен');
            $('#repayAmount').value = '';
            await load();
        } catch (error) { fail(error); }
    });
}

/* --- Профиль --- */
async function initProfile() {
    try {
        const user = await api('/users/me');
        $('#fullName').textContent = user.full_name;
        $('#email').textContent = user.email;
        $('#profileRows').innerHTML = `<div class="row"><div class="row-main"><b>Телефон</b><small>${esc(user.phone)}</small></div></div>
            <div class="row"><div class="row-main"><b>Email</b><small>${esc(user.email)}</small></div></div>
            <div class="row"><div class="row-main"><b>В 고객ной базе с</b><small>${fmtDate(user.created_at)}</small></div></div>
            <div class="row"><div class="row-main"><b>Авторизация</b><small>JWT · Bearer</small></div></div>`;
    } catch (error) { fail(error); }
    $('#logoutBtn').addEventListener('click', () => {
        localStorage.removeItem(TOKEN_KEY);
        location.href = '/login';
    });
}

const inits = {
    login: initLogin,
    register: initRegister,
    dashboard: initDashboard,
    accounts: initAccounts,
    deposit: initDeposit,
    withdraw: initWithdraw,
    transfer: initTransfer,
    history: initHistory,
    credits: initCredits,
    credit_apply: initCreditApply,
    credit_detail: initCreditDetail,
    profile: initProfile
};
function boot() {
    setupTheme();
    setupNav();
    if (!['login', 'register'].includes(page) && !token()) {
        location.replace('/login');
        return;
    }
    inits[page]?.();
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
else boot();
