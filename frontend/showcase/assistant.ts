import {chinaDate,addDays} from '../src/format';
import type {ConversationState,InterpretRequest,ConditionDraft} from '../src/types';

let session:ConversationState;
export function create() {
  session={conversation_id:crypto.randomUUID(),revision:0,generation:0,operation_id:null,
    draft:{place:null,place_type:null,check_in:null,check_out:null,nights:null,rooms:null,adults:null,
      children_ages:null,children_count:null,budget_fen:null,budget_basis:null,notes:[],visits:[]},
    client_sequence:0,status:'idle',question:'',missing:[],query:null,warnings:[],data_mode:'test',
    error:null,provider:null,model:null};
  return session;
}

// Support the desktop assistant's example replies, without sending input to an LLM.
function supplement(d:ConditionDraft,input:string) {
  const digits='零一二三四五六七八九';
  const text=input.trim().replace(/(\d)\s+(?=间|位|个|名|人|成人|岁|元|晚)/g,'$1').replace(/两/g,'二').replace(/[一二三四五六七八九](?=\s*(?:晚|间|位|个|名|人|成人|岁))/g,c=>String(digits.indexOf(c)));
  const place=text.match(/广州|上海|杭州|深圳|成都|北京|南京|重庆|苏州|厦门|武汉|西安|长沙|珠海|青岛/)?.[0]
    ?? (!d.place&&/^[\u4e00-\u9fff]{2,10}$/.test(text)&&!/(明天|入住|儿童|成人|今天|酒店|后天)/.test(text)?text:null);
  if(place){d.place=place;d.place_type='城市'}
  if(/这是(地铁站|城市|详细地址)/.test(text))d.place_type=text.slice(2);
  const day=text.match(/今天|今晚|明天|明晚|后天/);
  if(day)d.check_in=chinaDate(day[0]==='后天'?2:day[0].startsWith('明')?1:0);
  const date=text.match(/(?:(\d{4})[-年])?(\d{1,2})[月-](\d{1,2})/);
  if(date)d.check_in=(date[1]||chinaDate().slice(0,4))+'-'+date[2].padStart(2,'0')+'-'+date[3].padStart(2,'0');
  const nights=text.match(/(\d+)\s*晚/);
  if(nights)d.nights=Number(nights[1]);
  if(d.check_in&&d.nights&&d.nights<=28&&Number.isFinite(Date.parse(d.check_in))) d.check_out=addDays(d.check_in,d.nights);
  const rooms=text.match(/(\d+)\s*间/),adults=text.match(/(\d+)\s*(?:位|个|名)?\s*(?:成人|大人|人)/);
  if(rooms)d.rooms=Number(rooms[1]);
  if(adults)d.adults=Number(adults[1]);
  const ages=Array.from(text.matchAll(/(\d+)\s*岁/g),m=>Number(m[1]));
  if(/(?:没有|无|不带|没带|0个?)(?:儿童|小孩|孩子)/.test(text)){d.children_count=0;d.children_ages=[]}
  else if(ages.length){d.children_count=ages.length;d.children_ages=ages}
  const budget=text.match(/(?:预算|每晚|房价)\s*(?:为|是|不超过|改成)?\s*(\d+)/)?.[1]??text.match(/(\d+)\s*元/)?.[1];
  if(budget){d.budget_fen=Number(budget)*100;d.budget_basis='per_night'}
  if(/取消预算|不限预算/.test(text)){d.budget_fen=null;d.budget_basis=null}
}
export function interpret(input:InterpretRequest):ConversationState {
  const draft={...session.draft};
  for(const text of input.user_inputs) supplement(draft,text);
  const {place,check_in,check_out,adults,rooms,children_ages,budget_fen,nights}=draft;
  const invalid=Boolean(check_in&&(!Number.isFinite(Date.parse(check_in))||check_in<chinaDate()||
    new Date(check_in).toISOString().slice(0,10)!==check_in))||
    (nights!==null&&(nights<1||nights>28))||(rooms!==null&&(rooms<1||rooms>4))||
    (adults!==null&&(adults<1||adults>8))||(children_ages?.length??0)>4||!!children_ages?.some(age=>age>17);
  session={...session,draft,operation_id:input.operation_id,status:'succeeded',revision:session.revision+1,
    generation:session.generation+1,client_sequence:input.client_sequence,missing:invalid?['合法的日期和入住条件']:[],
    warnings:['仅按本地示例规则整理，复杂需求请直接在表单核对。'],
    query:!invalid&&place&&check_in&&check_out&&rooms&&adults&&children_ages?{
      place,place_type:draft.place_type as '城市'|'地铁站'|'详细地址',check_in,check_out,adults,rooms,
      children_ages,budget_fen,poi_name:null,country_region:'中国大陆',waypoints:[],accepts_dormitory:false,limit:20
    }:null};
  return session;
}
