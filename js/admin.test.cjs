const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(__dirname+'/admin.js','utf8');
const admin='0xB3Ec5f2bbB80e90ec457165d13EF469893a54951';
const zero='0x0000000000000000000000000000000000000000';
const storageKey=`iploan-deployment:v2:7601:${admin.toLowerCase()}`;
async function boot(options={}) {
  const state={deploys:0,grants:0,revokes:0,connects:0,posts:[],granted:[],isAdmin:true,confirm:true,...options};
  const elements=new Map();
  function el(id) { if(!elements.has(id)) elements.set(id,{value:id==='adminBank'?admin:'0x1111111111111111111111111111111111111111',textContent:''});return elements.get(id); }
  el('roleName').value='EVALUATOR_ROLE';
  const storage=new Map();
  if(state.previous)storage.set(storageKey,JSON.stringify({txHash:'0xold'}));
  const provider={getNetwork:async()=>({chainId:7601n}),getTransaction:async()=>({from:admin,to:null,data:state.badData?'0xbad':'0xfeed',chainId:7601n,value:0n}),getTransactionReceipt:async()=>state.receipt||null};
  const makeTx=async()=>({hash:'0xnew',wait:async()=>({status:1})});
  const grant=async(role,account)=>{state.grants++;state.granted.push([role,account]);return makeTx();};grant.staticCall=async()=>{};
  const revoke=async()=>{state.revokes++;return makeTx();};revoke.staticCall=async()=>{};
  const cfg={chainId:7601,enabled:!!state.enabled,managerAddress:state.enabled?'0xmanager':null,abi:state.enabled?[]:undefined,roleMembers:{BORROWER_ROLE:[],EVALUATOR_ROLE:[],BANK_ROLE:[]},
    ...(state.adminPassword?{adminPassword:true}:{})};
  const context=vm.createContext({location:{hostname:'127.0.0.1'},document:{getElementById:el},
    IPLoanChain:{init:async()=>{},connect:async()=>{state.connects++;return{address:admin,provider,signer:{}};},config:()=>cfg,transactionOverrides:()=>({})},
    ethers:{ZeroAddress:zero,ZeroHash:'0xzero',id:x=>x,getAddress:x=>x,
      Contract:class {contractVersion=async()=>2;hasRole=async(role,account)=>role==='0xzero'?(account===admin?state.isAdmin:state.granted.some(([r,a])=>r==='0xzero'&&a===account)):!!state.hasRole;grantRole=grant;revokeRole=revoke;
        getRoleMemberCount=async()=>1+state.granted.filter(([r])=>r==='0xzero').length;getRoleMember=async(role,i)=>[admin,...state.granted.filter(([r])=>r==='0xzero').map(([,a])=>a)][i];},
      ContractFactory:class {getDeployTransaction=async()=>({data:'0xfeed'});deploy=async()=>{state.deploys++;return{deploymentTransaction:()=>({hash:'0xnew',wait:async()=>({status:1})}),getAddress:async()=> '0xmanager',accessSBT:async()=> '0xsbt',debtNFT:async()=> '0xnft'};}}},
    fetch:async(url,init)=>init?.method==='POST'?(state.posts.push([url,JSON.parse(init.body)]),state.refuse?{ok:false,json:async()=>({message:state.refuse})}:{ok:true,json:async()=>(state.unchanged?{status:'unchanged'}:{status:'confirmed',txHash:'0xserver'})}):state.noArtifact?{ok:false,json:async()=>({message:'404'})}:({ok:true,json:async()=>({abi:[{type:'function',name:'submitApplication',inputs:Array(5)},{type:'function',name:'confirmEvaluation',inputs:Array(state.oldAbi?4:5)}],bytecode:'0xfeed',compiler:{version:'0.8.24+commit.test',evmVersion:'paris'}})}),
    localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},confirm:()=>state.confirm});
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
