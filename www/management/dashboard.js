const $=id=>document.getElementById(id);
const groups={player:'Người chơi',test:'Tiền tố qa_',seed:'Mẫu có sẵn'};
let page=1,busy=false;
const number=value=>Number.isFinite(Number(value))?Number(value).toLocaleString('vi-VN'):'—';
const date=value=>value?new Date(value*1000).toLocaleString('vi-VN'):'—';
function status(message='',error=false){$('status').textContent=message;$('status').classList.toggle('error',error);}
function node(tag,text,className){const e=document.createElement(tag);if(text!=null)e.textContent=text;if(className)e.className=className;return e;}
function showLogin(){ $('dashboard').hidden=true;$('session').hidden=true;$('login-panel').hidden=false;$('accounts').replaceChildren();$('detail').close();$('delete-dialog').close();$('detail-body').replaceChildren(); }
async function api(path,body){const r=await fetch('/api/management/'+path,{method:body?'POST':'GET',headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined,cache:'no-store'});const data=await r.json();if(!r.ok){if(r.status===401)showLogin();throw new Error(data.error||'Không đọc được dữ liệu server.');}return data;}
function enter(username){$('login-panel').hidden=true;$('dashboard').hidden=false;$('session').hidden=false;$('operator').textContent=username;}
function cell(row,text){row.append(node('td',text));}
async function load(){
 if(busy)return;busy=true;$('refresh').disabled=true;status('Đang đọc dữ liệu…');
 try{
  const query=new URLSearchParams({page,search:$('search').value.trim(),category:$('category').value});
  const [summary,data]=await Promise.all([api('summary'),api('players?'+query)]);
  $('total').textContent=number(summary.total);$('characters').textContent=number(summary.withCharacter);$('seeds').textContent=number(summary.categories.seed);$('tests').textContent=number(summary.categories.test);$('updated').textContent='Cập nhật: '+date(summary.generatedAt);
  page=data.page;const rows=[];
  for(const account of data.accounts){const row=node('tr');cell(row,account.username);const tag=node('td');tag.append(node('span',groups[account.category],'tag'));row.append(tag);cell(row,account.level??'Chưa tạo');cell(row,number(account.tankCount));cell(row,account.currency.length?account.currency.map(number).join(' / '):'—');cell(row,date(account.created));const action=node('td'),button=node('button','Xem chi tiết');button.type='button';button.disabled=!account.profileId;button.onclick=()=>detail(account.profileId);action.append(button);const remove=node('button','Xóa vĩnh viễn tài khoản','danger');remove.type='button';remove.onclick=()=>prepareDelete(account.username);action.append(remove);row.append(action);rows.push(row);}
  $('accounts').replaceChildren(...rows);$('empty').hidden=data.total>0;$('page-label').textContent=`${number(data.total)} tài khoản · Trang ${data.page}/${data.pages}`;$('prev').disabled=page<=1;$('next').disabled=page>=data.pages;status();
 }catch(error){status(error.message,true);}finally{busy=false;$('refresh').disabled=false;}
}
async function detail(id){
 status('Đang đọc tiến trình…');
 try{const data=await api('players/'+id);$('detail-title').textContent=data.username;
  const body=$('detail-body');body.replaceChildren();const cards=node('div',null,'details');
  for(const [label,value] of [['Mã nhân vật',data.profileId],['Cấp nhân vật',data.level],['Tank sở hữu',data.tankCount],['VIP',data.vip],['Sao quân hàm',data.militaryStars],['Điểm xếp hạng',data.elo],['Xu',data.currency[0]],['Xu khóa',data.currency[1]],['Bạc',data.currency[2]]]){const card=node('div');card.append(node('span',label),node('strong',value==null?'—':number(value)));cards.append(card);}
  body.append(cards,node('h3','Tiến trình PvE'),node('p',`Chặng đầu: ${number(data.pve.clears)} lần hoàn thành · Hạng tốt nhất: ${number(data.pve.best_grade)}`));
  const entries=Object.entries(data.pve.maps);if(entries.length)body.append(node('p',entries.map(([map,v])=>`Map ${map}: ${number(v.clears)} lần, hạng ${number(v.best_grade)}`).join(' · ')));
  body.append(node('h3','Kho vật phẩm'),node('p',Object.entries(data.inventory).map(([bin,count])=>`Ngăn ${bin}: ${number(count)} mục`).join(' · ')||'Chưa có dữ liệu'));
  body.append(node('h3','Tank và kinh nghiệm'));const table=node('table'),head=node('tr');for(const title of ['Mã tank','Cấp','EXP','Số trận'])head.append(node('th',title));table.append(head);for(const tank of data.tanks){const row=node('tr');for(const value of [tank.tank_id,tank.level,tank.exp,tank.war_count])cell(row,value==null?'—':number(value));table.append(row);}const wrap=node('div',null,'table-wrap');wrap.append(table);body.append(wrap);$('detail').showModal();status();
 }catch(error){status(error.message,true);}
}
let pendingDelete=null;
async function prepareDelete(username){
 try{pendingDelete=await api('delete-preview',{username});$('delete-title').textContent='Xóa vĩnh viễn tài khoản '+username;$('delete-warning').textContent=pendingDelete.warnings.join(' ');$('delete-instruction').textContent='Nhập chính xác: XOA '+username;$('delete-confirm').value='';$('delete-password').value='';$('delete-error').textContent='';$('delete-dialog').showModal();$('delete-confirm').focus();}
 catch(error){status(error.message,true);}
}
$('cancel-delete').onclick=()=>{$('delete-dialog').close();pendingDelete=null;$('delete-password').value='';};
$('delete-dialog').addEventListener('close',()=>{$('delete-password').value='';pendingDelete=null;});
$('delete-form').onsubmit=async event=>{
 event.preventDefault();if(!pendingDelete)return;
 if($('delete-confirm').value!=='XOA '+pendingDelete.intent.target.username){$('delete-error').textContent='Tên xác nhận chưa khớp.';return;}
 $('confirm-delete').disabled=true;const password=$('delete-password').value;$('delete-password').value='';
 try{const result=await api('delete',{...pendingDelete,confirmation:$('delete-confirm').value,password});$('delete-dialog').close();$('detail').close();await load();status(result.message);}
 catch(error){$('delete-error').textContent=error.message;status(error.message,true);}
 finally{$('confirm-delete').disabled=false;}
};
$('login-form').onsubmit=async event=>{event.preventDefault();$('login').disabled=true;status('Đang xác thực…');const password=$('password').value;$('password').value='';try{const data=await api('login',{username:$('username').value.trim(),password});enter(data.username);await load();}catch(error){status(error.message,true);}finally{$('login').disabled=false;}};
$('logout').onclick=async()=>{try{await api('logout',{});location.assign('/html5/');}catch(error){status(error.message,true);}};
$('filter').onsubmit=event=>{event.preventDefault();page=1;load();};$('refresh').onclick=load;$('prev').onclick=()=>{page--;load();};$('next').onclick=()=>{page++;load();};$('close-detail').onclick=()=>$('detail').close();
try{const data=await api('session');enter(data.username);await load();}catch{showLogin();status();}
