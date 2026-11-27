const byId = id => document.getElementById(id);
const csrf = document.body.dataset.csrf;
function notice(message) {
  const box = byId('notice');
  box.textContent = message;
  box.hidden = false;
}
async function send(path, body, type, button) {
  button.disabled = true;
  try {
    const res = await fetch(path, {method:'POST',headers:{'X-CSRF-Token':csrf,'Content-Type':type},body});
    if (res.redirected) { location.assign(res.url); return; }
    if (res.status === 401) { location.assign('/login'); return; }
    const problem = await res.json();
    if (problem.errors) {
      document.querySelectorAll('[data-field]').forEach(input => {
        const row = input.closest('#rows tr');
        const key = (row ? [...byId('rows').rows].indexOf(row)+'.' : '')+input.dataset.field;
        const message = problem.errors[key] || '';
        input.classList.toggle('invalid',Boolean(message));
        input.setAttribute('aria-invalid',Boolean(message));
        input.nextElementSibling.textContent = message;
      });
      document.querySelector('.invalid')?.focus();
    }
    notice(problem.message);
  } catch { notice('Request interrupted. Refresh to check the latest order state.'); }
  finally { button.disabled = false; }
}
byId('logout')?.addEventListener('click',e=>send('/logout','{}','application/json',e.currentTarget));
byId('upload')?.addEventListener('click',()=>byId('file').click());
byId('file')?.addEventListener('change',e=>{
  const file = e.target.files[0];
  if (!file) return;
  if (file.size > 5*1024*1024) notice('Choose a PDF no larger than 5 MB.');
  else { notice('Reading purchase order…'); send('/upload',file,'application/pdf',byId('upload')); }
  e.target.value='';
});
function fields(node) {
  return Object.fromEntries([...node.querySelectorAll('[data-field]')].map(el=>[el.dataset.field,el.value]));
}
byId('add')?.addEventListener('click',()=>{
  const row = byId('rows').insertRow();
  for (const key of ['sku','description','quantity','price','amount']) {
    const cell = row.insertCell();
    cell.innerHTML='<label><input><small class="bad"></small></label>';
    cell.querySelector('input').dataset.field=key;
    cell.querySelector('input').setAttribute('aria-label',key);
  }
  row.insertCell().innerHTML='<button class="remove" aria-label="Remove row">×</button>';
  byId('no-lines').hidden = true;
  row.querySelector('input').focus();
});
byId('rows')?.addEventListener('click',e=>{
  if (!e.target.matches('.remove')) return;
  e.target.closest('tr').remove();
  byId('no-lines').hidden = byId('rows').rows.length>0;
});
document.querySelectorAll('[data-action]').forEach(button=>button.addEventListener('click',()=>{
  const data = fields(document.querySelector('.grid'));
  data.lines = [...byId('rows').rows].map(fields);
  const body={version:Number(byId('order').dataset.version),fields:data,remark:byId('remark')?.value || ''};
  send(location.pathname+'/'+button.dataset.action,JSON.stringify(body),'application/json',button);
}));
