import {recommendParallel} from '../src/parallelRecommendations.ts';

const $ = id => document.getElementById(id);
const places = ['广州塔', '沙面岛', '北京路'];
const sources = {rollinggo:'道旅', tuniu:'途牛', flyai:'飞猪'};
// All prices, addresses, routes and IDs below are fictional. No external requests.
const inns = [
  ['云岸小筑','道旅','江景大床房',368,105,71],
  ['木棉里酒店','途牛','庭院双床房',298,310,68],
  ['南风公馆','道旅','舒适大床房',228,76,195],
  ['水榭行馆','途牛','江景套房',518,334,190],
  ['榕下客栈','飞猪','待核对',null,195,215],
];
const districts = ['滨江','西关','骑楼'];
const distances = [[860,480,1420,1160,null],[1050,1250,630,840,null],[560,980,1150,440,null]];
const state = {scene:0, walk:false, timeout:false, selected:null};
const names = inns.map((inn,i)=>({ ...Object.fromEntries(
  ['name','source','room','price','x','y'].map((key,j)=>[key,inn[j]])),id:i+1 }));

function results(budget) {
  const now = Date.now(), stamp = new Date(now).toISOString();
  const quotes = {}, walks = {}, index = {};
  const batch = {
    context:{budget_fen:budget*100, rooms:1, check_in:'2026-12-20',check_out:'2026-12-21'},
    sources:Object.entries(sources).map(([id,name])=>{
      const source = {id,name};
      const hotels = [], candidates = [];
      if(id==='tuniu' && state.timeout) return {id,candidates,status:'unavailable'};
      for(const inn of names.filter(x=>x.source===name)) {
        const address = districts[state.scene] + '路 ' + (12*inn.id) + ' 号';
        const hotel = {id:inn.id,name:inn.name,address};
        if (id==='flyai') {
          index['flyai:'+candidates.length] = inn;
          candidates.push(hotel);
          continue;
        }
        const key = id+':'+inn.id;
        index[key] = inn;
        hotels.push({...hotel,currency:'CNY',reference_price_fen:inn.price*100});
        quotes[key] = {source,request_id:id,hotel_id:inn.id,queried_at:stamp,
          status:'complete',occupancy_status:'matched',quotes:[{qualification:{
            tier:'qualified',budget:{verdict:inn.price<=budget?'pass':'fail',basis:'total'}}}]};
        const metres = distances[state.scene][inn.id-1];
        if(state.walk && metres!=null) walks[key] = {metres,expiresAt:now+300000};
      }
      return {id,candidates,search:id==='flyai'?null:{request_id:id,source,hotels,queried_at:stamp}};
    })
  };
  return recommendParallel(batch,quotes,walks,false,now).map(row=>({...row,inn:index[row.key]}));
}

function map(rows,current) {
  const {x,y} = current.inn;
  const line = current.walkMetres==null?'':`<path d="M210 125 H${x} V${y}" stroke="#b94823" stroke-width="4" stroke-dasharray="6 4" fill="none"/>`;
  $('map').innerHTML = `<svg aria-hidden="true" viewBox="0 0 420 250">
    <defs><pattern id="streets" width="87" height="56" patternTransform="rotate(-12)" patternUnits="userSpaceOnUse"><rect width="87" height="56" rx="5" fill="#eee9da" stroke="#fffdf6" stroke-width="5"/><path d="M34 0v56M0 31h87" stroke="#f9f7ec" stroke-width="2"/></pattern></defs>
    <path d="M0 0h420v250H0z" fill="url(#streets)"/>
    <path d="m0 56 44-10 15 58-59 16m335-91 60-13 12 55-60 16M119 201l36-8 12 57h-36" fill="#c1d7b1"/>
    <path d="M-10 135C135 103 179 223 429 118" stroke="#a1d9d9" stroke-width="30" fill="none"/>
    <path d="M-5 125H425M105 0v250M310 0v250M0 68h420M0 192h420M208 0v250" stroke="#fffefa" stroke-width="7"/>
    ${line}<circle cx="210" cy="125" r="10" fill="#dc6034" stroke="white" stroke-width="4"/>
  </svg><span class="point">${places[state.scene]}</span>
    ${rows.map(r=>`<button class="pin" data-id="${r.inn.id}" aria-label="定位${r.name}" aria-pressed="${r===current}" style="left:${r.inn.x/4.2}%;top:${r.inn.y/2.5}%">${price(r)}</button>`).join('')}
    <small>位置示意 · 非实际地图</small>`;
}

function price(row) {return row.hasReference?'¥'+row.inn.price:'待询价'}
function render() {
  const budget = Number($('budget').value);
  const rows = results(budget);
  const current = rows.find(row=>row.inn.id===state.selected) || rows[0];
  state.selected = current.inn.id;
  const n = rows.filter(row=>row.verifiedRoom).length;
  $('amount').textContent = '¥'+budget;
  $('title').textContent = places[state.scene]+'附近 · '+rows.length+' 家';
  $('walk').innerHTML = state.walk?'收起步行路线 ×':'查步行路线 ↗';
  $('walk').setAttribute('aria-pressed',state.walk);
  $('timeout').textContent = state.timeout?'恢复途牛结果':'模拟途牛超时';
  $('timeout').setAttribute('aria-pressed',state.timeout);
  $('status').textContent = (state.timeout?'途牛超时，保留其他 2 个来源。':'3 个来源返回。')+
    (n?n+' 家符合预算，1 家待询价。':'暂无已核实的预算内房型，可调高预算。')+
    (state.walk&&n?'同档按步行距离排序。':'');
  $('list').innerHTML = rows.map((r,i)=>`
    <button class="result" data-id="${r.inn.id}" aria-pressed="${r===current}" aria-controls="detail">
      <span class="number">0${i+1}</span>
      <span class="info"><b>${r.name}</b> <em>${r.source}</em>
      <small>${r.inn.room} · ${r.walkMetres==null?r.address:'步行 '+r.walkMetres+' 米'}</small></span>
      <strong>${price(r)}</strong>
    </button>`).join('');
  map(rows,current);
  $('detail').innerHTML = `<h3>${current.name}<span>${current.verifiedRoom?'房型已核对':'仅有线索'}</span></h3>
    <p>${current.reasons.join('。')}。</p>
    <p>${current.verifiedRoom?(budget===current.inn.price?'房价正好符合预算上限。':'每晚低于预算上限 '+(budget-current.inn.price)+' 元。')+(state.walk?'':'点击「查步行路线」可按距离重新排序。'):'缺少房价，不参与预算判断。'}</p>`;
}
$('scenes').innerHTML = places.map((p,i)=>`<button aria-pressed="${i===0}">${p}</button>`).join('');
[...$('scenes').children].forEach((button,i)=>button.onclick=()=>{
  state.scene=i;
  [...$('scenes').children].forEach(b=>b.setAttribute('aria-pressed',b===button));
  state.selected=null;render();
});
for(const id of ['timeout','walk']) $(id).onclick=()=>{state[id]=!state[id];state.selected=null;render()};
$('budget').oninput=()=>{state.selected=null;render()};
for (const id of ['list','map']) $(id).onclick=event=>{
  const button = event.target.closest('button[data-id]');
  if(!button) return;
  state.selected=Number(button.dataset.id);
  render();
  $(id).querySelector('[data-id="'+state.selected+'"]').focus({preventScroll:true});
  if(id==='list' && matchMedia('(max-width: 760px)').matches) $('map').scrollIntoView({block:'nearest'});
};
render();
