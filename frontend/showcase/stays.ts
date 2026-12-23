import type {Hotel, ParallelSearchRequest, ParallelSearchResponse, SearchInput,
  SearchResponse, Source, QuotesResponse, RoomQuote} from '../src/types';

const catalog = [
  ['云岸小筑',368,860],['南风公馆',228,1420],['栖木花园酒店',458,960],
  ['木棉里酒店',298,480],['水榭行馆',518,1160],['松间客舍',198,1220],
  ['听澜酒店',326,780],['知秋庭院',398,1060],['榕下客栈',null,610]
] as const;
const searches = new Map<string,SearchResponse>();
const samples = (place:string):Hotel[] => catalog.map(([name,price],i)=>({
  id:i+1, name, address:place+' · '+['滨江路','花园路','文昌路'][i%3]+(i+1)*12+'号',
  image_url:null, hotel_stars:null, guest_score:null,
  reference_price_fen:price===null?null:price*100,currency:'CNY',
  booking_url:null, unverified:['合成示例，不提供预订']
}));
export function distance(id:number) {return catalog[id-1][2]}
export function lookup(request:string) {
  const result=searches.get(request);
  if (!result) throw new Error('演示查询已过期，请重新搜索。');
  return result;
}
export function findHotel(request:string,id:number) {
  const hotel=lookup(request).hotels.find(h=>h.id===id);
  if(!hotel) throw new Error('请重新选择演示酒店。');
  return hotel;
}
export function page(request_id:string,context:SearchInput,source:Source,current_page=1):SearchResponse {
  const pool=samples(context.poi_name||context.place);
  const options=(source.id==='rollinggo'?pool.slice(0,3):pool.slice(3,8))
    .filter(h=>context.budget_fen===null||h.reference_price_fen!<=context.budget_fen);
  const next=source.id==='tuniu'&&current_page===1&&options.length>3;
  const hotels=next?options.slice(0,3):options;
  const response:SearchResponse={request_id,context,queried_at:new Date().toISOString(),source,
    status:next?'partial':'complete',current_page,next_page:next?2:null,hotels,
    coverage:{returned_count:hotels.length,requested_limit:context.limit,limited:next},
    data_mode:'test',warnings:['合成住宿与报价，仅用于演示。'],error:null};
  searches.set(request_id,response);
  return response;
}

export function parallel({operation_id,query}:ParallelSearchRequest):ParallelSearchResponse {
  // A destination-based follow-up can coexist with the original result list.
  if (!query.poi_name) searches.clear();
  const timeout=document.querySelector<HTMLInputElement>('#timeout')?.checked===true;
  const first=page(operation_id+'-r',query,{id:'rollinggo',name:'道旅'});
  const second=timeout?null:page(operation_id+'-t',query,{id:'tuniu',name:'途牛'});
  const clue=samples(query.poi_name||query.place)[8];
  searches.set('flyai:'+operation_id,{...first,source:{id:'flyai',name:'飞猪'},hotels:[{...clue,id:1}]});
  const base={http_used:0,observed_at:first.queried_at,unavailable_reason:null,candidates:[]};
  return {operation_id,context:query,status:timeout||second?.next_page?'partial':'complete',sources:[
    {...base,id:'rollinggo',status:'complete',search:first},
    {...base,id:'tuniu',status:second?.status??'unavailable',search:second,unavailable_reason:timeout?'TIMEOUT':null},
    {...base,id:'flyai',status:'complete',search:null,candidates:[{
      name:clue.name,address:clue.address,star:null,price_text:null,nearby_transit:null,coordinates_present:false
    }]}
  ]};
}

export function rooms(request_id:string,hotel_id:number):QuotesResponse {
  const {context,source}=lookup(request_id);
  const hotel=findHotel(request_id,hotel_id);
  const nights=(Date.parse(context.check_out)-Date.parse(context.check_in))/86400000;
  const count=context.rooms;
  const guests=context.adults+context.children_ages.length;
  const quote=(upgrade:boolean):RoomQuote=>{
    const amount=hotel.reference_price_fen!+(upgrade?5800:0);
    const total=amount*nights*count;
    const fits=guests<=(upgrade?4:2);
    const within=context.budget_fen===null||amount<=context.budget_fen;
    const room=upgrade?'庭院家庭房':'舒适大床房';
    const reasons=[...(!fits?['每房人数超过示例容量']:[]),...(!within?['每晚价格超过预算']:[])];
    return {
      id:room,room_name:room,amount_fen:amount,plan_name:upgrade?'含早套餐':'基础房价',currency:'CNY',
      price_basis:'supplier_average',source_inventory_observed:null,bed_type:upgrade?'双床':'大床',
      meal:upgrade?'含早餐':'无早餐',cancellation:{text:upgrade?'入住前一天可取消':'不可退款',can_cancel:upgrade},
      on_request:false,max_occupancy:upgrade?4:2,room_size_sqm:upgrade?38:24,unverified:['实际库存与价格待核实'],
      reference:{ready:fits,items:[{field:'occupancy_capacity',status:fits?'verified':'blocked',
        label:'示例入住人数',note:fits?'人数符合示例房型':'超出示例容量'}]},
      qualification:{
        tier:reasons.length?'excluded':'reference',reasons,conditions:[{
          condition:'occupancy_capacity',label:'入住人数',verdict:fits?'pass':'fail',basis:'demo',
          detail:'每房 '+guests+' 人',presumed:false,accepted:false
        }],
        budget:{budget_fen:context.budget_fen,compared_fen:amount,verdict:within?'pass':'fail',
          basis:context.budget_fen===null?'no_budget':'nightly_verified',
          detail:context.budget_fen===null?'未设置预算':within?'示例价格在预算内':'超出预算'},
        fees:{nights,rooms:count,room_charge_fen:total,mandatory_fees_fen:0,deposit_fen:null,
          deposit_refundable:null,discount_fen:null,discount_applied_fen:0,total_known_fen:total,
          per_room_night_fen:amount,tax_basis:'unknown',unknown_items:['实际税费'],notes:['合成房价，按每房每晚计算'],
          lines:[{kind:'room_charge',label:'房费',amount_fen:amount,per:'room_night',
            total_fen:total,counted:true,note:count+' 间 × '+nights+' 晚'}]}
      }
    };
  };
  return {request_id,hotel_id,hotel_name:hotel.name,context,source,queried_at:new Date().toISOString(),
    status:'complete',data_mode:'test',booking_url:null,booking_status:'unavailable',
    occupancy_status:'matched',booking_context_issues:[],occupancy_context_issues:[],
    bookability:{ready:false,items:[{field:'inventory_quantity',status:'blocked',label:'库存',note:'演示不提供库存'}]},
    qualified_lowest_id:null,quotes:[quote(false),quote(true)],decision:null,warnings:[],error:null};
}
