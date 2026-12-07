const LOCAL_ADMIN = ['127.0.0.1', 'localhost'].includes(location.hostname);
const ADMIN_API = globalThis.IPLOAN_API_BASE || (LOCAL_ADMIN ? 'http://127.0.0.1:5001/api' : 'https://iploan-api.mustree.kr/api');
let deploying = false, deployedAddress = null;
const result = document.getElementById('adminResult');
const el = id => document.getElementById(id);
const allowedRoles = ['BORROWER_ROLE', 'EVALUATOR_ROLE', 'BANK_ROLE'];
async function getJSON(url) {
  const response = await fetch(url, { cache: 'no-store' });
  const data = await response.json();
  if (!response.ok) throw new Error(data.message || '서버 조회 실패');
  return data;
}
async function postJSON(url, body) {
  const response = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const data = await response.json();
  if (!response.ok) throw new Error(data.message || '서버 요청 실패');
  return data;
}
// New wallets hold no MST for gas. Adding an address (or saving a 담당 배정) sends a little from the admin wallet when the
// address holds less than the floor; same amounts as GAS_TOP_UP_WEI / GAS_FLOOR_WEI in server/admin_roles.py.
const GAS_TOP_UP = '0.0001', GAS_FLOOR = '0.00005';
function gasLine(g) {
  const who = shortAddr(g.wallet) + ': ';
  if (g.status === 'sent') return who + `가스 ${ethers.formatEther(g.amount)} MST 보냄 (거래 ${g.txHash})`;
  if (g.status === 'enough') return who + `가스 잔액 충분 (${ethers.formatEther(g.balance)} MST), 보내지 않음`;
  return who + '가스를 보내지 못했습니다. ' + g.message;
}
// MetaMask mode: the admin wallet sends it, after its own confirm. A failure here leaves the role change done.
async function walletTopUp({ provider, signer }, address) {
  try {
    const balance = await provider.getBalance(address);
    if (balance >= ethers.parseEther(GAS_FLOOR)) return gasLine({ wallet: address, status: 'enough', balance });
    if (!confirm(`${address} 의 가스 잔액이 ${ethers.formatEther(balance)} MST입니다. 관리자 지갑에서 ${GAS_TOP_UP} MST를 보냅니다. MetaMask에서 승인하세요.`)) return '가스 보내기를 취소했습니다.';
    const tx = await signer.sendTransaction({ to: address, value: ethers.parseEther(GAS_TOP_UP), ...IPLoanChain.transactionOverrides() });
    await tx.wait(1, 120000);
    return gasLine({ wallet: address, status: 'sent', amount: ethers.parseEther(GAS_TOP_UP), txHash: tx.hash });
  } catch (error) {
    return error.code === 4001 || error.code === 'ACTION_REJECTED' ? '가스 보내기를 취소했습니다.' : gasLine({ wallet: address, status: 'failed', message: error.shortMessage || error.message });
  }
}
// On when the API holds an admin password and signing key (server/admin_roles.py); otherwise the admin wallet signs.
const passwordMode = () => Boolean(IPLoanChain.config()?.adminPassword);
async function action(work) {
  if (deploying) return;
  deploying = true;
  try { await work(); }
  catch (error) { result.textContent += '\n' + (error.code === 4001 ? 'MetaMask 승인을 취소했습니다.' : error.shortMessage || error.message); }
  finally { deploying = false; }
}
async function refreshAdmin() {
  await IPLoanChain.init(ADMIN_API);
  const cfg = IPLoanChain.config();
  if (passwordMode()) {
    el('adminPasswordField').hidden = false;
    el('walletPanel').hidden = true;
    el('adminAuthHelp').textContent = '주소 추가·회수는 관리자 비밀번호로 하고, 거래는 서버의 관리자 지갑이 서명합니다.';
  }
  if (!cfg?.enabled) return;
  el('roleMembers').textContent = allowedRoles.map(role => role + '\n' + (cfg.roleMembers[role] || []).join('\n')).join('\n\n');
  try { renderAssignments(await getJSON(`${ADMIN_API}/admin/assignments`)); }
  catch (error) { el('assignRows').innerHTML = `<tr><td colspan="3">${esc(error.message)}</td></tr>`; }
}
// 담당 배정 (server/assignments.py): who reviews whose applications. Row '*' is the default for every other borrower.
let assignments = null;
const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
const shortAddr = a => a ? a.slice(0, 6) + '…' + a.slice(-4) : '';
const ruleOf = borrower => borrower === '*' ? assignments.default : assignments.rules.find(r => r.borrower.toLowerCase() === borrower.toLowerCase());
function effective(borrower, field) {
  const own = borrower === '*' ? '' : ruleOf(borrower)?.[field];
  const picked = own || assignments.default[field];
  return picked ? `<span style="font-family:var(--font-mono)" title="${esc(picked)}">${esc(shortAddr(picked))}</span>${own ? '' : borrower === '*' ? '' : ' <span class="hint">기본</span>'}` : '<span class="hint">임의</span>';
}
function renderAssignments(data) {
  if (!data?.default || !Array.isArray(data.rules)) return;
  assignments = data;
  const members = IPLoanChain.config()?.roleMembers || {};
  const borrowers = members.BORROWER_ROLE || [];
  el('assignRows').innerHTML = [['*', '기본 (따로 정하지 않은 모든 차주)'], ...borrowers.map(b => [b, b])].map(([b, label]) =>
    `<tr><td>${b === '*' ? esc(label) : `<span style="font-family:var(--font-mono)" title="${esc(b)}">${esc(shortAddr(b))}</span>`}</td><td>${effective(b, 'evaluator')}</td><td>${effective(b, 'bank')}</td></tr>`).join('');
  const current = el('assignBorrower').value;
  el('assignBorrower').innerHTML = [['*', '기본 (따로 정하지 않은 모든 차주)'], ...borrowers.map(b => [b, b + (ruleOf(b) ? ' · 따로 정함' : '')])]
    .map(([v, label]) => `<option value="${esc(v)}">${esc(label)}</option>`).join('');
  if (current === '*' || borrowers.includes(current)) el('assignBorrower').value = current;
  el('assignForm').hidden = !passwordMode();
  fillAssignment();
}
function fillAssignment() {
  if (!assignments) return;
  const borrower = el('assignBorrower').value || '*';
  const members = IPLoanChain.config()?.roleMembers || {};
  const rule = ruleOf(borrower) || {};
  for (const [field, role, id] of [['evaluator', 'EVALUATOR_ROLE', 'assignEvaluator'], ['bank', 'BANK_ROLE', 'assignBank']]) {
    const blank = borrower === '*' ? '지정 안 함 (등록된 주소 중 임의)' : '기본 따름';
    el(id).innerHTML = [['', blank], ...(members[role] || []).filter(a => a.toLowerCase() !== borrower.toLowerCase()).map(a => [a, a])]
      .map(([v, label]) => `<option value="${esc(v)}">${esc(label)}</option>`).join('');
    el(id).value = rule[field] || '';
  }
}
el('assignBorrower').onchange = fillAssignment;
for (const [button, remove] of [['saveAssignment', false], ['removeAssignment', true]]) {
  el(button).onclick = () => action(async () => {
    const password = el('assignPassword').value || el('adminPassword').value;
    if (!password) throw new Error('관리자 비밀번호를 입력하세요.');
    const borrower = el('assignBorrower').value || '*';
    if (remove && borrower === '*') throw new Error('기본 배정은 지울 수 없습니다. 지정 안 함으로 저장하세요.');
    const body = remove ? { password, borrower, remove: true } : { password, borrower, evaluator: el('assignEvaluator').value, bank: el('assignBank').value };
    if (!remove) result.textContent = '배정 저장 중… (가스가 없는 담당자에게는 MST를 보내고 확정까지 기다립니다)';
    const saved = await postJSON(`${ADMIN_API}/admin/assignments`, body);
    renderAssignments(saved);
    result.textContent = remove ? '이 차주의 따로 정한 배정을 지웠습니다. 이제 기본 배정을 따릅니다.'
      : ['배정을 저장했습니다. 이후 접수·평가 통과부터 적용됩니다.', ...(saved.gas || []).map(gasLine)].join('\n');
  });
}
async function managerContext() {
  const ctx = await IPLoanChain.connect();
  const cfg = IPLoanChain.config();
  const target = cfg?.managerAddress || deployedAddress;
  if (!target) throw new Error('먼저 새 계약을 배포하고 API에 계약 주소를 설정하세요.');
  // The API serves the connected Manager's ABI, so role management works where build artifacts are not published.
  const abi = cfg?.enabled ? cfg.abi : (await getJSON('blockchain/artifacts/IPLoanManager.json')).abi;
  const manager = new ethers.Contract(target, abi, ctx.signer);
  if (Number(await manager.contractVersion()) !== 2) throw new Error('다중 담당자 계약이 아닙니다.');
  if (!(await manager.hasRole(ethers.ZeroHash, ctx.address))) throw new Error('이 계약의 관리자 지갑으로 전환하세요.');
  return { ...ctx, manager };
}
el('deployManager').onclick = () => action(async () => {
  if (!LOCAL_ADMIN) throw new Error('새 계약 배포는 로컬 화면에서 진행하세요.');
  const ctx = await IPLoanChain.connect();
  if (IPLoanChain.config()?.enabled) throw new Error('API의 IPLOAN_MANAGER_ADDRESS를 비운 상태에서 배포하세요. 기존 계약은 유지됩니다.');
  if (Number((await ctx.provider.getNetwork()).chainId) !== 7601) throw new Error('Mustsem(7601)에서 배포하세요.');
  const evaluator = ethers.getAddress(el('adminEvaluator').value.trim());
  const bank = ethers.getAddress(el('adminBank').value.trim());
  if ([evaluator, bank].includes(ethers.ZeroAddress) || evaluator === bank) throw new Error('평가사와 은행은 서로 다른 영주소가 아닌 주소여야 합니다.');
  const artifact = await getJSON('blockchain/artifacts/IPLoanManager.json');
  // Evaluator is fixed at submission, bank/reviewer at a passing evaluation: both calls take 5 arguments.
  const inputs = name => artifact.abi.find(a => a.type === 'function' && a.name === name)?.inputs.length;
  if (!artifact.compiler?.version?.startsWith('0.8.24+') || artifact.compiler.evmVersion !== 'paris' || inputs('submitApplication') !== 5 || inputs('confirmEvaluation') !== 5) throw new Error('새 다중 담당자 계약을 먼저 컴파일하세요.');
  const factory = new ethers.ContractFactory(artifact.abi, artifact.bytecode, ctx.signer);
  const request = await factory.getDeployTransaction(ctx.address, evaluator, bank);
  const storageKey = `iploan-deployment:v2:7601:${ctx.address.toLowerCase()}`;
  const previous = JSON.parse(localStorage.getItem(storageKey) || 'null');
  if (previous) {
    const old = await ctx.provider.getTransaction(previous.txHash);
    if (!old || old.from.toLowerCase() !== ctx.address.toLowerCase() || old.to !== null || old.chainId !== 7601n || old.value !== 0n || old.data.toLowerCase() !== request.data.toLowerCase()) throw new Error('이전 배포와 현재 설정이 다릅니다. 이전 거래 상태를 먼저 확인하세요.');
    const receipt = await ctx.provider.getTransactionReceipt(previous.txHash);
    if (!receipt) throw new Error('이전 배포가 미확정입니다. 중복 배포하지 말고 거래 확정을 기다리세요.');
    if (receipt.status !== 1) throw new Error('이전 배포가 실패했습니다. 실패 원인을 확인하세요.');
    deployedAddress = receipt.contractAddress;
    result.textContent = `기존 새 계약 배포 확인: ${deployedAddress}\n거래: ${previous.txHash}\nAPI의 IPLOAN_MANAGER_ADDRESS를 이 주소로 설정하고 다시 시작하세요.`;
    return;
  }
  localStorage.setItem(storageKey, 'null'); localStorage.removeItem(storageKey);
  if (!confirm(`Mustsem에 새 계약 3개를 생성합니다. 관리자 ${ctx.address}, 첫 평가사 ${evaluator}, 첫 은행 ${bank}. MetaMask에서 가스 요금을 확인하고 승인하세요.`)) return;
  const manager = await factory.deploy(ctx.address, evaluator, bank, IPLoanChain.transactionOverrides());
  const tx = manager.deploymentTransaction();
  deployedAddress = await manager.getAddress();
  result.textContent = `배포 전송: ${tx.hash}\nManager: ${deployedAddress}\n확정 대기 중…`;
  localStorage.setItem(storageKey, JSON.stringify({ address: deployedAddress, txHash: tx.hash }));
  await tx.wait(1, 120000);
  result.textContent = `배포 완료\nManager: ${deployedAddress}\nSBT: ${await manager.accessSBT()}\nNFT: ${await manager.debtNFT()}\n거래: ${tx.hash}\n\nAPI의 IPLOAN_MANAGER_ADDRESS를 이 주소로 설정해 다시 시작한 후 차주·평가사·은행 주소를 추가하세요. 서버가 신청 시 평가사를, 평가 통과 시 은행·여신심사역을 배정합니다.`;
});
// The admin role is only granted, and only from the current admin's wallet: never through the password route.
for (const [button, grant, admin] of [['grantRole', true], ['revokeRole', false], ['grantAdmin', true, true]]) {
  el(button).onclick = () => action(async () => {
    const role = admin ? 'DEFAULT_ADMIN_ROLE' : el('roleName').value;
    if (!admin && !allowedRoles.includes(role)) throw new Error('관리할 역할을 선택하세요.');
    const address = ethers.getAddress(el(admin ? 'newAdminAddress' : 'roleAddress').value.trim());
    if (address === ethers.ZeroAddress) throw new Error('영주소는 등록할 수 없습니다.');
    if (passwordMode() && !admin) {
      const password = el('adminPassword').value;
      if (!password) throw new Error('관리자 비밀번호를 입력하세요.');
      if (!confirm(`${role}: ${address} 권한을 ${grant ? '추가' : '회수'}합니다.${grant ? '' : ' 진행 중인 담당 신청의 실행도 중단됩니다.'}`)) return;
      result.textContent = '권한 변경 전송 중…';
      const sent = await postJSON(`${ADMIN_API}/admin/roles`, { password, role, address, grant });
      result.textContent = (sent.status === 'unchanged' ? '이미 요청한 권한 상태입니다.' : `권한 변경 완료\n거래: ${sent.txHash}`) + (sent.gas ? '\n' + gasLine(sent.gas) : '');
      await refreshAdmin();
      return;
    }
    const ctx = await managerContext(), { manager } = ctx;
    const roleId = admin ? ethers.ZeroHash : ethers.id(role);
    if (await manager.hasRole(roleId, address) === grant) {
      result.textContent = '이미 요청한 권한 상태입니다.';
      if (grant && !admin) result.textContent += '\n' + await walletTopUp(ctx, address);
      return;
    }
    if (!confirm(admin ? `${address} 에 관리자 권한을 부여합니다. 이 주소는 지금 관리자와 같은 권한(주소 추가·회수, 관리자 추가)을 갖고, 이 화면에서는 회수할 수 없습니다. MetaMask에서 승인하세요.`
      : `${role}: ${address} 권한을 ${grant ? '추가' : '회수'}합니다. ${grant ? '' : '진행 중인 담당 신청의 실행도 중단됩니다. '}MetaMask에서 승인하세요.`)) return;
    const overrides = IPLoanChain.transactionOverrides();
    const fn = grant ? manager.grantRole : manager.revokeRole;
    await fn.staticCall(roleId, address, overrides);
    const tx = await fn(roleId, address, overrides);
    result.textContent = `권한 변경 전송: ${tx.hash}`;
    await tx.wait(1, 120000);
    result.textContent += '\n권한 변경 완료';
    if (grant && !admin) result.textContent += '\n' + await walletTopUp(ctx, address);
    if (admin) {
      const count = Number(await manager.getRoleMemberCount(roleId));
      result.textContent += '\n현재 관리자:\n' + (await Promise.all([...Array(count).keys()].map(i => manager.getRoleMember(roleId, i)))).join('\n');
    }
    await refreshAdmin();
  });
}
el('refreshAdmin').onclick = () => action(refreshAdmin);
const adminReady = action(refreshAdmin);
