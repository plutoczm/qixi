import type {TravelPlaceRequest,TravelPlacesResponse,TravelRouteRequest,TravelRouteResponse,
  NearbyResolveRequest,NearbyResolveResponse,ParallelNearbyExploreRequest,ParallelNearbyExploreResponse,
  NearbyWalkRequest,NearbyWalkResponse} from '../src/types';
import {findHotel,distance,lookup} from './stays';

const routes=new Map<string,TravelPlaceRequest>();
const anchors=new Map<string,NearbyResolveRequest>();
const stamp=()=>({status:'complete',data_mode:'test',queried_at:new Date().toISOString(),error:null} as const);
const coverage_note='合成地点与路线，未访问地图服务。';

export function places(id:number,input:TravelPlaceRequest):TravelPlacesResponse {
  const {provider,city,request_id}=input;
  const hotel=findHotel(request_id,id);
  const context_id=crypto.randomUUID();
  routes.set(context_id,input);
  const match={city,name_match:true,address_match:true,city_match:true};
  return {...stamp(),provider,request_id,hotel_id:id,hotel_name:hotel.name,context_id,expires_in_seconds:120,
    hotels:[{...match,id:'hotel',name:hotel.name,address:hotel.address}],
    restaurants:[{...match,id:'origin',name:input.destination_keyword||input.restaurant_keyword,address:city+' · 示范路 8 号'}],
    matching:{status:'matched',selected_id:'hotel',explanation:'示例酒店名称与地址一致',basis:'exact'},
    coverage_note,warnings:[]};
}

export function route(id:number,{request_id,context_id}:TravelRouteRequest):TravelRouteResponse {
  const input=routes.get(context_id);
  if(!input||input.request_id!==request_id) throw new Error('请重新检索地点');
  const {provider}=input;
  const taxi=provider==='didi';
  const hotel_name=findHotel(request_id,id).name;
  const restaurant_name=input.destination_keyword||input.restaurant_keyword;
  const metres=distance(request_id.startsWith('flyai:')?9:id);
  const pair={origin_name:restaurant_name,destination_name:hotel_name,point_precision:'poi_point'} as const;
  return {...stamp(),provider,request_id,hotel_id:id,hotel_name,restaurant_name,hotel_match_basis:'exact_fields',
    return_walk:taxi?null:{...pair,distance_meters:metres,duration_seconds:Math.round(metres*.8),night_access_verified:false},
    return_drive:taxi?null:{...pair,distance_meters:metres+820,duration_seconds:360,pickup_wait_verified:false,future_traffic_verified:false},
    walk_limit_status:taxi?'unverified':'within_1500',drive_limit_status:taxi?'unverified':'within_900',
    transport_status:taxi?'unknown_or_partial':'pass_walk_or_drive',subway:null,
    fares:taxi?[{name:'快车',lower_fen:1200,upper_fen:1800,capacity_verified:false,discount_eligibility_verified:false}]:[],
    current_reference_only:true,future_departure_verified:false,source_expiry_provided:false,
    opening_today:null,opening_week:null,return_trip:null,warnings:[]};
}

export function resolve(input:NearbyResolveRequest):NearbyResolveResponse {
  const {provider,keyword,city}=input;
  const context_id=crypto.randomUUID();
  anchors.set(context_id,input);
  return {...stamp(),context_id,provider,expires_in_seconds:120,coverage_note,
    options:[{id:'anchor',name:keyword,city,address:city+' · 示范路 8 号',category:'演示地点'}]};
}

export function nearby({anchor_id,context_id,request_id}:ParallelNearbyExploreRequest):ParallelNearbyExploreResponse {
  const point=anchors.get(context_id);
  if(!point)throw new Error('请重新选择地点');
  const pool=request_id?lookup(request_id).hotels:[];
  const hotels=pool.map(h=>({
    id:String(h.id),name:h.name,address:h.address!,city:point.city,straight_line_meters:distance(h.id)-180,
    source_hotel_id:h.id,source_match:'matched',walking_distance_meters:null,walking_duration_seconds:null,
    rating_status:'unavailable',map_rating:null,review_count:null,stayed_count:null,guest_review:null
  } as const));
  return {...stamp(),provider:point.provider,context_id,anchor_id,coverage_note,hotels,
    ranking_status:'not_comparable',ranking_reason:'示例仅提供距离与房价',
    recommendation_links:request_id?pool.map(h=>({hotel_id:h.id,request_id,hotel_option_id:String(h.id)})):[]};
}

export function walk({context_id,hotel_option_id}:NearbyWalkRequest):NearbyWalkResponse {
  const point=anchors.get(context_id);
  if(!point)throw new Error('请重新选择地点');
  const metres=distance(Number(hotel_option_id));
  return {...stamp(),context_id,hotel_option_id,provider:point.provider,distance_meters:metres,duration_seconds:Math.round(metres*.8)};
}
