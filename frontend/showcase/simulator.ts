import {chinaDate} from '../src/format';
import type {InterpretRequest,NearbyResolveRequest,NearbyWalkRequest,ParallelNearbyExploreRequest,
  ParallelSearchRequest,TravelPlaceRequest,TravelRouteRequest,SearchPageRequest} from '../src/types';
import {lookup,page,parallel,rooms} from './stays';
import {places,route,resolve,nearby,walk} from './travel';
import {create,interpret} from './assistant';

// No network fallback. A new desktop endpoint must explicitly opt in to the demo.
export async function simulate(url:string,body:unknown,signal?:AbortSignal) {
  signal?.throwIfAborted();
  if(url==='/api/health')return {status:'ok',provider:'rollinggo',web_ready:true,
    credential_configured:false,today_shanghai:chinaDate(),data_mode:'test',
    features:{parallel_search:true,developer_mode:false,dev_unlock:false}};
  if(url.endsWith('/cancel'))return {accepted:true};
  await new Promise(resolve=>setTimeout(resolve,url==='/api/search/parallel'?470:120));
  signal?.throwIfAborted();
  if(url==='/api/search/parallel')return parallel(body as ParallelSearchRequest);
  if(url==='/api/search/next'){
    const {request_id,expected_page}=body as SearchPageRequest;
    const prev=lookup(request_id);
    return page(request_id,prev.context,prev.source,expected_page);
  }
  if(url==='/api/conversations')return create();
  if(url.endsWith('/operations'))return interpret(body as InterpretRequest);
  if(url==='/api/places/resolve')return resolve(body as NearbyResolveRequest);
  if(url==='/api/places/nearby'||url==='/api/places/nearby/parallel')return nearby(body as ParallelNearbyExploreRequest);
  if(url==='/api/places/walk')return walk(body as NearbyWalkRequest);
  if(url==='/api/places/identity/status')return {...(body as object),status:'complete',revision:0,intent_seq:0,
    expires_in_seconds:120,bindings:[],eligible_pairs:[],reason:'演示仅展示已关联的酒店。',error:null};
  const match=url.match(/^\/api\/hotels\/(\d+)\/(.+)$/);
  if(match) {
    const id=Number(match[1]);
    if(match[2]==='quotes')return rooms((body as {request_id:string}).request_id,id);
    if(match[2]==='travel/places')return places(id,body as TravelPlaceRequest);
    if(match[2]==='travel/route')return route(id,body as TravelRouteRequest);
  }
  throw new Error('此功能需要本机服务，在线演示未连接外部接口。');
}
