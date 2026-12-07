const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(__dirname+'/admin.js','utf8');
const admin='0xB3Ec5f2bbB80e90ec457165d13EF469893a54951';
const zero='0x0000000000000000000000000000000000000000';
const storageKey=`iploan-deployment:v2:7601:${admin.toLowerCase()}`;
async function boot(options={}) {
  const state={deploys:0,grants:0,revokes:0,connects:0,posts:[],granted:[],sentGas:[],confirms:[],balance:10n**18n,isAdmin:true,confirm:true,...options};
  const elements=new Map();
  function el(id) { if(!elements.has(id)) elements.set(id,{value:id==='adminBank'?admin:'0x1111111111111111111111111111111111111111',textContent:''});return elements.get(id); }
  el('roleName').value='EVALUATOR_ROLE';
  const storage=new Map();
  if(state.previous)storage.set(storageKey,JSON.stringify({txHash:'0xold'}));
  const provider={getBalance:async()=>state.balance,getNetwork:async()=>({chainId:7601n}),getTransaction:async()=>({from:admin,to:null,data:state.badData?'0xbad':'0xfeed',chainId:7601n,value:0n}),getTransactionReceipt:async()=>state.receipt||null};
  const makeTx=async()=>({hash:'0xnew',wait:async()=>({status:1})});
  const grant=async(role,account)=>{state.grants++;state.granted.push([role,account]);return makeTx();};grant.staticCall=async()=>{};
  const revoke=async()=>{state.revokes++;return makeTx();};revoke.staticCall=async()=>{};
  const cfg={chainId:7601,enabled:!!state.enabled,managerAddress:state.enabled?'0xmanager':null,abi:state.enabled?[]:undefined,roleMembers:state.members||{BORROWER_ROLE:[],EVALUATOR_ROLE:[],BANK_ROLE:[]},
    ...(state.adminPassword?{adminPassword:true}:{})};
  const context=vm.createContext({location:{hostname:'127.0.0.1'},document:{getElementById:el},
    IPLoanChain:{init:async()=>{},connect:async()=>{state.connects++;return{address:admin,provider,signer:{sendTransaction:async tx=>{state.sentGas.push(tx);return{hash:'0xgas',wait:async()=>({status:1})};}}};},config:()=>cfg,transactionOverrides:()=>({})},
    ethers:{ZeroAddress:zero,ZeroHash:'0xzero',id:x=>x,getAddress:x=>x,parseEther:s=>BigInt(Math.round(Number(s)*1e18)),formatEther:v=>String(Number(BigInt(v))/1e18),
      Contract:class {contractVersion=async()=>2;hasRole=async(role,account)=>role==='0xzero'?(account===admin?state.isAdmin:state.granted.some(([r,a])=>r==='0xzero'&&a===account)):!!state.hasRole;grantRole=grant;revokeRole=revoke;
        getRoleMemberCount=async()=>1+state.granted.filter(([r])=>r==='0xzero').length;getRoleMember=async(role,i)=>[admin,...state.granted.filter(([r])=>r==='0xzero').map(([,a])=>a)][i];},
      ContractFactory:class {getDeployTransaction=async()=>({data:'0xfeed'});deploy=async()=>{state.deploys++;return{deploymentTransaction:()=>({hash:'0xnew',wait:async()=>({status:1})}),getAddress:async()=> '0xmanager',accessSBT:async()=> '0xsbt',debtNFT:async()=> '0xnft'};}}},
    fetch:async(url,init)=>url.includes('/admin/assignments')?(init?.method==='POST'&&state.posts.push([url,JSON.parse(init.body)]),{ok:true,json:async()=>state.assignments}):init?.method==='POST'?(state.posts.push([url,JSON.parse(init.body)]),state.refuse?{ok:false,json:async()=>({message:state.refuse})}:{ok:true,json:async()=>({...(state.unchanged?{status:'unchanged'}:{status:'confirmed',txHash:'0xserver'}),...(state.serverGas?{gas:state.serverGas}:{})})}):state.noArtifact?{ok:false,json:async()=>({message:'404'})}:({ok:true,json:async()=>({abi:[{type:'function',name:'submitApplication',inputs:Array(5)},{type:'function',name:'confirmEvaluation',inputs:Array(state.oldAbi?4:5)}],bytecode:'0xfeed',compiler:{version:'0.8.24+commit.test',evmVersion:'paris'}})}),
    localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},confirm:m=>(state.confirms.push(m),state.confirm)});
  vm.runInContext(source,context); await vm.runInContext('adminReady',context);
  return{state,el,storage,run:s=>vm.runInContext(s,context)};
}
test('deployment uses connected admin and persists a versioned recovery hash',async()=>{
  const h=await boot(); await h.el('deployManager').onclick();
  assert.equal(h.state.deploys,1);assert.equal(JSON.parse(h.storage.get(storageKey)).txHash,'0xnew');
});
test('pending deployment blocks duplicate broadcasts',async()=>{
  const h=await boot({previous:true});await h.el('deployManager').onclick();assert.equal(h.state.deploys,0);assert.match(h.el('adminResult').textContent,/미확정/);
});
test('already mined v2 deployment is reused',async()=>{
  const h=await boot({previous:true,receipt:{status:1,contractAddress:'0xexisting'}});await h.el('deployManager').onclick();assert.equal(h.state.deploys,0);assert.equal(h.run('deployedAddress'),'0xexisting');
});
test('mismatched previous deployment or cancelled approval cannot broadcast',async()=>{
  for(const opts of [{previous:true,badData:true},{confirm:false}]){const h=await boot(opts);await h.el('deployManager').onclick();assert.equal(h.state.deploys,0);}
});
test('non-admin cannot grant roles',async()=>{
  const h=await boot({enabled:true,isAdmin:false});await h.el('grantRole').onclick();assert.equal(h.state.grants,0);assert.match(h.el('adminResult').textContent,/관리자 지갑/);
});
test('registered admin can add each supported role using wallet signature',async()=>{
  for(const role of ['BORROWER_ROLE','EVALUATOR_ROLE','BANK_ROLE']){const h=await boot({enabled:true});h.el('roleName').value=role;await h.el('grantRole').onclick();assert.equal(h.state.grants,1);}
});
test('admin can revoke a role and duplicate grant is a no-op',async()=>{
  const h=await boot({enabled:true,hasRole:true});await h.el('grantRole').onclick();assert.equal(h.state.grants,0);await h.el('revokeRole').onclick();assert.equal(h.state.revokes,1);
});
test('artifact from an earlier contract signature is refused before deployment',async()=>{
  const h=await boot({oldAbi:true});await h.el('deployManager').onclick();assert.equal(h.state.deploys,0);assert.match(h.el('adminResult').textContent,/컴파일/);
});
test('role management uses the API ABI where build artifacts are not published',async()=>{
  const h=await boot({enabled:true,noArtifact:true});await h.el('grantRole').onclick();assert.equal(h.state.grants,1);
});
test('with an admin password the server changes the role and no wallet is asked',async()=>{
  const h=await boot({enabled:true,adminPassword:true});
  assert.equal(h.el('adminPasswordField').hidden,false);assert.equal(h.el('walletPanel').hidden,true);
  h.el('adminPassword').value='the admin password';h.el('roleName').value='BANK_ROLE';
  await h.el('grantRole').onclick();await h.el('revokeRole').onclick();
  const body={password:'the admin password',role:'BANK_ROLE',address:'0x1111111111111111111111111111111111111111'};
  assert.deepEqual(h.state.posts,[['http://127.0.0.1:5001/api/admin/roles',{...body,grant:true}],['http://127.0.0.1:5001/api/admin/roles',{...body,grant:false}]]);
  assert.match(h.el('adminResult').textContent,/권한 변경 완료\n거래: 0xserver/);
  assert.deepEqual([h.state.connects,h.state.grants,h.state.revokes],[0,0,0]);
});
test('a missing password, a cancelled confirm or a server refusal is shown and changes nothing',async()=>{
  const h=await boot({enabled:true,adminPassword:true});
  h.el('adminPassword').value='';await h.el('grantRole').onclick();
  assert.equal(h.state.posts.length,0);assert.match(h.el('adminResult').textContent,/비밀번호를 입력/);
  h.el('adminPassword').value='guess';h.state.confirm=false;await h.el('grantRole').onclick();assert.equal(h.state.posts.length,0);
  h.state.confirm=true;h.state.refuse='관리자 비밀번호가 맞지 않습니다.';await h.el('grantRole').onclick();
  assert.equal(h.state.posts.length,1);assert.match(h.el('adminResult').textContent,/비밀번호가 맞지 않습니다/);
  h.state.refuse=null;h.state.unchanged=true;await h.el('grantRole').onclick();assert.match(h.el('adminResult').textContent,/이미 요청한 권한 상태/);
});
test('without the server setting the password field stays hidden and the wallet signs',async()=>{
  const h=await boot({enabled:true});
  assert.notEqual(h.el('adminPasswordField').hidden,false);assert.notEqual(h.el('walletPanel').hidden,true);
  await h.el('grantRole').onclick();
  assert.deepEqual([h.state.posts.length,h.state.connects,h.state.grants],[0,1,1]);
});
test('the admin wallet grants the admin role to the address in its own field and the result lists the admins',async()=>{
  const h=await boot({enabled:true});const target='0x2222222222222222222222222222222222222222';
  h.el('newAdminAddress').value=target;h.el('roleName').value='BANK_ROLE';
  await h.el('grantAdmin').onclick();
  assert.deepEqual(h.state.granted,[['0xzero',target]]);assert.equal(h.state.revokes,0);
  assert.match(h.el('adminResult').textContent,new RegExp('권한 변경 완료\\n현재 관리자:\\n'+admin+'\\n'+target));
  await h.el('grantAdmin').onclick();
  assert.equal(h.state.grants,1);assert.match(h.el('adminResult').textContent,/이미 요청한 권한 상태/);
});
test('a wallet that is not an admin, or a cancelled confirm, grants no admin role',async()=>{
  for(const opts of [{isAdmin:false},{confirm:false}]){const h=await boot({enabled:true,...opts});await h.el('grantAdmin').onclick();assert.equal(h.state.grants,0);}
});
test('with an admin password the admin role still goes through the wallet, never the password route',async()=>{
  const h=await boot({enabled:true,adminPassword:true});h.el('adminPassword').value='the admin password';
  await h.el('grantAdmin').onclick();
  assert.deepEqual([h.state.posts.length,h.state.connects,h.state.grants],[0,1,1]);assert.equal(h.state.granted[0][0],'0xzero');
});
test('담당 배정 shows each borrower\'s own, default or random pick and saves the chosen pair with the password',async()=>{
  const R1='0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa1',R2='0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa2';
  const E1='0xeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee1',E2='0xeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee2',B1='0xbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb1';
  const assignments={default:{borrower:'*',evaluator:E1,bank:''},rules:[{borrower:R1,evaluator:E2,bank:B1}]};
  const h=await boot({enabled:true,adminPassword:true,members:{BORROWER_ROLE:[R1,R2],EVALUATOR_ROLE:[E1,E2],BANK_ROLE:[B1]},assignments});
  assert.equal(h.el('assignForm').hidden,false);
  const rows=h.el('assignRows').innerHTML.split('</tr>');
  assert.match(rows[0],/기본 \(따로 정하지 않은 모든 차주\)/);assert.match(rows[0],/0xeeee…eee1/);assert.match(rows[0],/임의/);
  assert.match(rows[1],/0xeeee…eee2/);assert.match(rows[1],/0xbbbb…bbb1/);assert.doesNotMatch(rows[1],/기본</);
  assert.match(rows[2],/0xeeee…eee1<\/span> <span class="hint">기본/);
  h.el('assignBorrower').value=R2;h.el('assignBorrower').onchange();
  h.el('assignEvaluator').value=E2;h.el('assignBank').value=B1;h.el('assignPassword').value='the admin password';
  await h.el('saveAssignment').onclick();
  assert.deepEqual(h.state.posts.at(-1),['http://127.0.0.1:5001/api/admin/assignments',{password:'the admin password',borrower:R2,evaluator:E2,bank:B1}]);
  assert.match(h.el('adminResult').textContent,/배정을 저장했습니다/);
  await h.el('removeAssignment').onclick();
  assert.deepEqual(h.state.posts.at(-1)[1],{password:'the admin password',borrower:R2,remove:true});
  h.el('assignBorrower').value='*';const count=h.state.posts.length;await h.el('removeAssignment').onclick();
  assert.equal(h.state.posts.length,count);assert.match(h.el('adminResult').textContent,/기본 배정은 지울 수 없습니다/);
});
test('without the admin password route the 담당 배정 form stays hidden',async()=>{
  const h=await boot({enabled:true,members:{BORROWER_ROLE:[],EVALUATOR_ROLE:[],BANK_ROLE:[]},assignments:{default:{borrower:'*',evaluator:'',bank:''},rules:[]}});
  assert.equal(h.el('assignForm').hidden,true);
});

test('the admin wallet sends 0.0001 MST to an added address with almost none, after its own confirm',async()=>{
  const h=await boot({enabled:true,balance:0n});await h.el('grantRole').onclick();
  assert.equal(h.state.grants,1);assert.equal(h.state.sentGas.length,1);
  assert.equal(h.state.sentGas[0].to,'0x1111111111111111111111111111111111111111');assert.equal(h.state.sentGas[0].value,10n**14n);
  assert.match(h.state.confirms.at(-1),/0.0001 MST를 보냅니다/);
  assert.match(h.el('adminResult').textContent,/권한 변경 완료\n0x1111…1111: 가스 0.0001 MST 보냄 \(거래 0xgas\)/);
  const again=await boot({enabled:true,hasRole:true,balance:0n});await again.el('grantRole').onclick();
  assert.deepEqual([again.state.grants,again.state.sentGas.length],[0,1]);
});
test('a wallet with enough MST, a revoke or the admin role gets no gas',async()=>{
  const h=await boot({enabled:true,balance:5n*10n**13n});await h.el('grantRole').onclick();
  assert.equal(h.state.sentGas.length,0);assert.match(h.el('adminResult').textContent,/가스 잔액 충분 \(0.00005 MST\), 보내지 않음/);
  const r=await boot({enabled:true,hasRole:true,balance:0n});await r.el('revokeRole').onclick();assert.equal(r.state.sentGas.length,0);
  const a=await boot({enabled:true,balance:0n});a.el('newAdminAddress').value='0x2222222222222222222222222222222222222222';await a.el('grantAdmin').onclick();assert.equal(a.state.sentGas.length,0);
});
test('cancelling the gas confirm still leaves the role added',async()=>{
  const h=await boot({enabled:true,balance:0n});
  let n=0;Object.defineProperty(h.state,'confirm',{get:()=>n++===0});  // the role confirm yes, the gas confirm no
  await h.el('grantRole').onclick();
  assert.deepEqual([h.state.grants,h.state.sentGas.length],[1,0]);assert.match(h.el('adminResult').textContent,/권한 변경 완료\n가스 보내기를 취소했습니다/);
});
test('the password route shows what the server did about gas',async()=>{
  const h=await boot({enabled:true,adminPassword:true,serverGas:{wallet:'0x1111111111111111111111111111111111111111',status:'sent',amount:'100000000000000',txHash:'0xservergas'}});
  h.el('adminPassword').value='the admin password';await h.el('grantRole').onclick();
  assert.match(h.el('adminResult').textContent,/권한 변경 완료\n거래: 0xserver\n0x1111…1111: 가스 0.0001 MST 보냄 \(거래 0xservergas\)/);
  h.state.serverGas={wallet:'0x1111111111111111111111111111111111111111',status:'failed',message:'관리자 지갑의 MST 잔액이 부족합니다.'};await h.el('grantRole').onclick();
  assert.match(h.el('adminResult').textContent,/가스를 보내지 못했습니다. 관리자 지갑의 MST 잔액이 부족합니다/);
  assert.equal(h.state.sentGas.length,0);
});
test('saving a 담당 배정 lists the gas sent to the named evaluator and bank',async()=>{
  const E1='0xeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee1',B1='0xbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb1';
  const assignments={default:{borrower:'*',evaluator:'',bank:''},rules:[],gas:[{wallet:E1,status:'sent',amount:'100000000000000',txHash:'0xg1'},{wallet:B1,status:'enough',balance:'10000000000000000'}]};
  const h=await boot({enabled:true,adminPassword:true,members:{BORROWER_ROLE:[],EVALUATOR_ROLE:[E1],BANK_ROLE:[B1]},assignments});
  h.el('assignPassword').value='pw';h.el('assignEvaluator').value=E1;h.el('assignBank').value=B1;
  await h.el('saveAssignment').onclick();
  assert.equal(h.el('adminResult').textContent,'배정을 저장했습니다. 이후 접수·평가 통과부터 적용됩니다.\n0xeeee…eee1: 가스 0.0001 MST 보냄 (거래 0xg1)\n0xbbbb…bbb1: 가스 잔액 충분 (0.01 MST), 보내지 않음');
});
