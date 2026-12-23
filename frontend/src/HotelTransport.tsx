import {showcase} from './showcase';
import * as Collapsible from '@radix-ui/react-collapsible';
import {useEffect,useRef,useState} from 'react';
import TravelPanel from './TravelPanel';
import type {TransportObservation} from './TravelPanel';
import {money} from './format';
import type {Hotel,PlaceOption,SearchInput} from './types';

const sourceNames={amap:'高德',tencent:'腾讯',didi:'滴滴'};
const observedUntil=(observation:TransportObservation)=>Date.parse(observation.result.queried_at)+120000;

export type PlaceIdentity=Pick<PlaceOption,'name'|'address'|'city'>;
export type ConfirmedDestination=PlaceIdentity&{expiresAt:number;dataMode:TransportObservation['result']['data_mode']};

function comparablePlace(left:PlaceIdentity,right:PlaceIdentity) {
  return !!(left.name.trim()&&right.name.trim()&&left.address?.trim()&&right.address?.trim()&&left.city?.trim()&&right.city?.trim())
    && left.city.replace(/市$/,'')===right.city.replace(/市$/,'');
}

export function samePlace(left:PlaceIdentity,right:PlaceIdentity) {
  return comparablePlace(left,right)&&left.name===right.name&&left.address===right.address;
}

export default function HotelTransport({hotel,requestId,context,offline=false,destination,onObservation}:{
  hotel:Pick<Hotel,'id'|'name'|'address'>;requestId:string;context:SearchInput;offline?:boolean;
  destination?:ConfirmedDestination|null;
  onObservation?:(observation:TransportObservation)=>void;
}) {
  const [open,setOpen]=useState(false);
  const [current,setCurrent]=useState<TransportObservation|null>(null);
  const [now,setNow]=useState(Date.now);
  const [manualPair,setManualPair]=useState<{active:TransportObservation;companion:TransportObservation}|null>(null);
  const previous=useRef<{map:TransportObservation|null;fare:TransportObservation|null}>({map:null,fare:null});
  const active=current&&observedUntil(current)>now?current:null;
  const activeIsFare=active?.result.provider==='didi';
  const companion=activeIsFare?previous.current.map:previous.current.fare;

  const canCompare=active&&companion&&observedUntil(companion)>now
    && companion.result.data_mode===active.result.data_mode
    && companion.result.request_id===active.result.request_id
    && companion.result.hotel_id===active.result.hotel_id;
  const exactPair=canCompare&&samePlace(active.origin,companion.origin)&&samePlace(active.hotel,companion.hotel);
  const manualReady=canCompare&&!exactPair
    && comparablePlace(active.origin,companion.origin)&&comparablePlace(active.hotel,companion.hotel);
  const confirmed=manualReady&&manualPair?.active===active&&manualPair.companion===companion;
  const paired=exactPair||confirmed?companion.result:null;
  const map=activeIsFare?paired:active?.result;
  const taxi=activeIsFare?active?.result:paired;
  const fare=taxi?.fares.find(item=>item.name==='快车'&&item.upper_fen!==null)
    ??taxi?.fares.find(item=>item.upper_fen!==null);
  const walk=map?.return_walk;
  const drive=map?.return_drive;
  const fareText=fare?.upper_fen!=null
    ? `¥${fare.lower_fen!=null&&fare.lower_fen!==fare.upper_fen?money(fare.lower_fen)+'–':''}${money(fare.upper_fen)}`
    : null;

  const nextExpiry=active?Math.min(observedUntil(active),canCompare?observedUntil(companion):Infinity):null;
  useEffect(()=>{
    if(nextExpiry===null)return;
    const timer=window.setTimeout(()=>setNow(Date.now()),Math.max(nextExpiry-Date.now(),1));
    return ()=>window.clearTimeout(timer);
  },[nextExpiry]);

  function showResult(observation:TransportObservation|null) {
    setManualPair(null);
    if(observation) {
      const kind=observation.result.provider==='didi'?'fare':'map';
      previous.current[kind]=observation;
      onObservation?.(observation);
    }
    setNow(Date.now());
    setCurrent(observation);
  }

  return <Collapsible.Root className="hotel-transport" open={open} onOpenChange={setOpen}>
    <div className="travel-launch">
      <Collapsible.Trigger className="text-button travel-trigger">
        {open?'收起交通':offline?'位置与返程':'查交通'}
        <span className="travel-chevron" aria-hidden="true"/>
      </Collapsible.Trigger>
      {active&&(walk||drive||fareText)&&<div className="hotel-transport-summary" role="status">
        <p>{!showcase&&active.result.data_mode==='test'?'模拟 · ':''}{active.result.restaurant_name} → 酒店{confirmed?' · 地点已人工核对':''}</p>
        <dl className="hotel-transport-metrics">
          {map&&walk&&<div>
            <dt>步行</dt>
            <dd><strong>约 {Math.ceil(walk.duration_seconds/60)} 分钟</strong><small>{walk.distance_meters.toLocaleString('zh-CN')} 米 · {sourceNames[map.provider]}</small></dd>
          </div>}
          {map&&drive&&<div>
            <dt>驾车</dt>
            <dd><strong>约 {Math.ceil(drive.duration_seconds/60)} 分钟</strong><small>{sourceNames[map.provider]} · 不含候车</small></dd>
          </div>}
          {fare&&fareText&&<div>
            <dt>{fare.name}当前估价</dt>
            <dd><strong>{fareText}</strong><small>滴滴</small></dd>
          </div>}
        </dl>
      </div>}
    </div>
    <Collapsible.Content className="hotel-transport-content">
      {manualReady&&<details className="transport-identity-review">
        <summary>核对两家来源的地点</summary>
        <p>分别核对两家来源的出发点和酒店。确认仅用于并列显示本次时间和估价。</p>
        {[active,companion].map(observation=><div key={observation.result.provider}>
          <strong>{sourceNames[observation.result.provider]}</strong>
          <p>出发点 · {observation.origin.name} · {observation.origin.city} · {observation.origin.address}</p>
          <p>酒店 · {observation.hotel.name} · {observation.hotel.city} · {observation.hotel.address}</p>
        </div>)}
        <button type="button" className="button outline" onClick={()=>{
          if(confirmed){setManualPair(null);return;}
          const checkedAt=Date.now();
          setNow(checkedAt);
          if(observedUntil(active)>checkedAt&&observedUntil(companion)>checkedAt){
            setManualPair({active,companion});
          }
        }}>{confirmed?'撤销地点核对':'确认两端各自是同一地点'}</button>
      </details>}
      <TravelPanel hotel={hotel} requestId={requestId} context={context} offline={offline}
        destination={destination&&destination.expiresAt>Date.now()?destination:null} onResult={showResult}/>
    </Collapsible.Content>
  </Collapsible.Root>;
}
