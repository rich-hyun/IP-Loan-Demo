// No-wallet demo mode of chain.js: no MetaMask object exists in these tests at all.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const source = fs.readFileSync(`${__dirname}/chain.js`, 'utf8');
const manager = '0x2222222222222222222222222222222222222222';
const wallets = { borrower: '0x1111111111111111111111111111111111111111', evaluator: '0x3333333333333333333333333333333333333333',
  bank: '0x4444444444444444444444444444444444444444' };
const application = { id: 'LN-TEST', appKey: '0xkey', docCid: 'bafytestcid', docFileHash: '0xhash', amount: 70,
  borrowerWallet: wallets.borrower, evaluatorWallet: wallets.evaluator, bankWallet: wallets.bank, managerAddress: manager, chainId: 31337 };

async function harness(storage = new Map(), state = {}) {
  Object.assign(state, { logins: [], transactions: [], syncs: 0, ...state });
  const reply = (body, ok = true, status = ok ? 200 : 409) => ({ ok, status, json: async () => body });
  const context = vm.createContext({
    console, setTimeout, alert() {},
    document: { getElementById: () => null },
    localStorage: { getItem: k => storage.get(k), removeItem: k => storage.delete(k), setItem: (k, v) => storage.set(k, v) },
    ethers: { ZeroAddress: '0x0000000000000000000000000000000000000000', id: s => 'ref:' + s },
    fetch: async (url, options = {}) => {
      const body = options.body ? JSON.parse(options.body) : null;
      if (url.endsWith('/chain/config')) return reply({ enabled: true, chainId: 31337, managerAddress: manager, abi: [], networkName: 'Local MVP',
        ...(state.walletMode ? {} : { demo: true, demoWallets: wallets }) });
      if (url.endsWith('/auth/demo-login')) {
        state.logins.push(body.role);
        return reply({ token: 'token-' + body.role + '-' + state.logins.length, address: wallets[body.role], roles: [body.role], role: body.role });
      }
      if (url.endsWith('/auth/me')) return state.expired ? reply({ message: 'expired' }, false, 401) : reply({ address: 'x', roles: [] });
      if (url.endsWith('/auth/logout')) return reply({ status: 'ok' });
      if (url.endsWith('/demo-transaction')) {
        state.transactions.push({ ...body, authorization: options.headers.Authorization });
        return state.refuse ? reply({ message: state.refuse }, false) : reply({ status: 'confirmed', txHash: '0xdemo' });
      }
      state.syncs++;
      return reply({ ...application, chainStatus: 'Evaluating' });
    },
  });
  vm.runInContext(source, context);
  await context.IPLoanChain.init('/api');
  return { api: context.IPLoanChain, state, storage };
}

test('sign-in needs no wallet: the first role by default, every role offered in the menu', async () => {
  const h = await harness();
  assert.equal(h.api.demo(), true);
  const session = await h.api.login();
  assert.equal(session.address, wallets.borrower);
  assert.equal(session.role, 'borrower');
  assert.deepEqual([...session.roles], ['borrower', 'evaluator', 'bank']);
  assert.deepEqual({ ...h.api.proof(wallets.borrower) }, { login: 'token-borrower-1' });
  assert.deepEqual({ ...(await h.api.connect('BORROWER_ROLE', wallets.borrower)) }, { address: wallets.borrower });
});

test('choosing another role signs in as that role wallet, and a reload resumes it', async () => {
  const h = await harness();
  await h.api.login();
  assert.equal((await h.api.login({ role: 'bank' })).address, wallets.bank);
  assert.deepEqual(h.state.logins, ['borrower', 'bank']);
  const reloaded = await harness(h.storage);
  assert.equal((await reloaded.api.restore()).address, wallets.bank);
  assert.equal(reloaded.state.logins.length, 0);
  assert.equal((await reloaded.api.login()).role, 'bank');  // the last role, not the default
  const expired = await harness(h.storage, { expired: true });
  assert.equal(await expired.api.restore(), null);
});

test('demo sessions are kept apart from wallet sessions', async () => {
  const storage = new Map([['iploan-sessions', JSON.stringify({ [wallets.bank]: { address: wallets.bank, token: 'wallet-token', roles: ['bank'] } })]]);
  const h = await harness(storage);
  assert.equal(await h.api.restore(), null);
  await h.api.login({ role: 'bank' });
  assert.match(storage.get('iploan-sessions'), /wallet-token/);
  assert.match(storage.get('iploan-demo-sessions'), /token-bank-1/);
});

test('each chain action is one server-signed transaction followed by the usual sync', async () => {
  const h = await harness();
  await h.api.login({ role: 'borrower' });
  const registered = await h.api.register(application);
  assert.equal(registered.chainStatus, 'Evaluating');
  await h.api.login({ role: 'evaluator' });
  await h.api.evaluate(application, { cid: 'bafyreport', hash: '0xreporthash', appraisedValue: 100, bankWallet: wallets.bank });
  await h.api.login({ role: 'bank' });
  await h.api.approve(application, true);
  await h.api.approve(application, false);
  await h.api.repay(application, 30, 'REF-1');
  assert.deepEqual(h.state.transactions.map(t => [t.action, [...t.args]]), [['submit', []], ['evaluate', ['0xreporthash']],
    ['approve', []], ['reject', []], ['repay', ['30', 'ref:REF-1']]]);
  assert.deepEqual(h.state.transactions.map(t => t.authorization), ['Bearer token-borrower-1', 'Bearer token-evaluator-2',
    'Bearer token-bank-3', 'Bearer token-bank-3', 'Bearer token-bank-3']);
  assert.equal(h.state.syncs, 5);
});

test('another role cannot act, and a server refusal is shown without a sync', async () => {
  const h = await harness();
  await h.api.login({ role: 'borrower' });
  await assert.rejects(h.api.approve(application, true), /BANK_ROLE 권한이 없습니다/);
  await assert.rejects(h.api.register({ ...application, borrowerWallet: wallets.bank }), /담당 지갑/);
  assert.equal(h.state.transactions.length, 0);
  h.state.refuse = '현재 신청 단계에서 실행할 수 없습니다.';
  await assert.rejects(h.api.register(application), /현재 신청 단계/);
  assert.equal(h.state.syncs, 0);
});

test('logout ends the demo session, and wallet mode is untouched by the demo code', async () => {
  const h = await harness();
  await h.api.login();
  await h.api.logout();
  assert.equal(h.api.session(), null);
  assert.equal(await h.api.restore(), null);
  const wallet = await harness(new Map(), { walletMode: true });
  assert.equal(wallet.api.demo(), false);
  await assert.rejects(wallet.api.connect(), /MetaMask를 설치하세요/);
});
