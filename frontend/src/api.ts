import type {Health, QuotesResponse, SearchInput, SearchResponse, SearchPageRequest, TravelPlaceRequest, TravelPlacesResponse, TravelRouteRequest, TravelRouteResponse,ConversationState,InterpretRequest,CancelInterpretRequest} from './types';

async function request<T>(url: string, body?: unknown, signal?: AbortSignal, method: 'POST' | 'PUT' = 'POST'): Promise<T> {
  if (import.meta.env.MODE==='showcase') {
    const {simulate} = await import('../showcase/simulator');
    return await simulate(url,body,signal) as T;
  }
  let response: Response;
  try {
    response = await fetch(url, body === undefined ? {signal} : {
      method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body),signal,
    });
  } catch(reason) {
    // A deliberate stop or timeout is owned by the caller, never converted into network failure.
    if(reason instanceof Error && reason.name==='AbortError') throw reason;
    if(reason instanceof TypeError) {
      throw Object.assign(new Error('网络连接失败，请检查网络后再手动重试。'),{code:'NETWORK_ERROR'});
    }
    throw reason;
  }
  let data: unknown;
  try {data=await response.json();} catch {
    if (response.ok) throw new Error('暂时无法读取查询结果，请稍后手动重试。');
    // Many gateways return HTML for 502/503/429: preserve the status instead of reporting bad JSON.
    const message=response.status===429 ? '请求频繁，请稍后再手动重试。'
      : response.status>=500 ? '服务暂时不可用，请稍后再手动重试。'
      : '查询暂时不可用，请稍后手动重试。';
    throw Object.assign(new Error(message),{status:response.status});
  }
  if (!response.ok) {
    const candidate=data && typeof data==='object' && !Array.isArray(data)
      ? (data as {error?:{message?:unknown;code?:unknown}}).error : undefined;
    const fallback=response.status===429 ? '请求频繁，请稍后再手动重试。'
      : response.status>=500 ? '服务暂时不可用，请稍后再手动重试。'
      : '查询暂时不可用，请稍后手动重试。';
    const message=typeof candidate?.message==='string' && candidate.message.trim()
      ? candidate.message : fallback;
    const code=typeof candidate?.code==='string' ? candidate.code : undefined;
    throw Object.assign(new Error(message),{code,status:response.status});
  }
  return data as T;
}
export const health = (signal?:AbortSignal) => request<Health>('/api/health',undefined,signal);
export const searchHotels = (input:SearchInput, signal:AbortSignal) => request<SearchResponse>('/api/search',input,signal);
export const parallelSearchHotels = (input:SearchInput, operationId:string, signal:AbortSignal) =>
  request<import('./types').ParallelSearchResponse>('/api/search/parallel',{query:input,operation_id:operationId},signal);
export const cancelParallelSearch = (operationId:string) =>
  request<{accepted:boolean}>('/api/search/parallel/'+encodeURIComponent(operationId)+'/cancel',{});
export const loadTuniuPage = (request_id:string,expected_page:number,signal:AbortSignal) => {
  const input:SearchPageRequest={request_id,expected_page};
  return request<SearchResponse>('/api/search/next',input,signal);
};
export const hotelQuotes = (hotelId:number,requestId:string,signal:AbortSignal) =>
  request<QuotesResponse>(`/api/hotels/${hotelId}/quotes`,{request_id:requestId},signal);

// Candidate discovery only: one bounded supplier call, never a quote.
export const discoverySearch = (input:SearchInput, signal:AbortSignal) =>
  request<import('./types').DiscoveryResponse>('/api/discovery',input,signal);

export const travelPlaces=(hotelId:number,input:TravelPlaceRequest,signal:AbortSignal)=>
  request<TravelPlacesResponse>(`/api/hotels/${hotelId}/travel/places`,input,signal);
export const travelRoute=(hotelId:number,input:TravelRouteRequest,signal:AbortSignal)=>
  request<TravelRouteResponse>(`/api/hotels/${hotelId}/travel/route`,input,signal);

export const createConversation=(signal:AbortSignal)=>request<ConversationState>('/api/conversations',{},signal);
export const getConversation=(id:string)=>request<ConversationState>(`/api/conversations/${id}`);
export const checkpointState=()=>request<import('./types').CheckpointState>('/api/checkpoint');
export const saveCheckpoint=()=>request<{status:'saved';checkpoint:import('./types').CheckpointState}>('/api/checkpoint',{});
export const resumeCheckpoint=()=>request<import('./types').CheckpointResume>('/api/checkpoint/resume');
export const interpretConditions=(id:string,input:InterpretRequest,signal:AbortSignal)=>request<ConversationState>(`/api/conversations/${id}/operations`,input,signal);
export const cancelInterpretation=(id:string,input:CancelInterpretRequest)=>request<ConversationState>(`/api/conversations/${id}/cancel`,input);

export const recallHotels=(input:import('./types').RecallInput,signal:AbortSignal)=>
 request<import('./types').RecallResponse>('/api/recall',input,signal);
export const cancelRecall=(id:string)=>request<{accepted:boolean}>('/api/recall/'+id+'/cancel',{});

export const branchWalkBatch=(input:import('./types').BranchWalkBatchRequest,signal:AbortSignal)=>
 request<import('./types').BranchWalkBatchResponse>('/api/branch-walk/batch',input,signal);
export const branchWalkRoute=(input:import('./types').BranchWalkRouteRequest,signal:AbortSignal)=>
 request<import('./types').BranchWalkPair>('/api/branch-walk/route',input,signal);
export const cancelBranchWalk=(id:string)=>request<{accepted:boolean}>('/api/branch-walk/'+id+'/cancel',{});

export const continueRecall=(input:import('./types').RecallContinueRequest,signal:AbortSignal)=>
 request<import('./types').RecallResponse>('/api/recall/continue',input,signal);


// User-triggered map POI and hotel distance evidence; none are automatic calls.
export const resolveNearby=(input:import('./types').NearbyResolveRequest,signal:AbortSignal)=>
  request<import('./types').NearbyResolveResponse>('/api/places/resolve',input,signal);
export const exploreNearby=(input:import('./types').NearbyExploreRequest,signal:AbortSignal)=>
  request<import('./types').NearbyExploreResponse>('/api/places/nearby',input,signal);
export const exploreParallelNearby=(input:import('./types').ParallelNearbyExploreRequest,signal:AbortSignal)=>
  request<import('./types').ParallelNearbyExploreResponse>('/api/places/nearby/parallel',input,signal);
export const walkNearby=(input:import('./types').NearbyWalkRequest,signal:AbortSignal)=>
  request<import('./types').NearbyWalkResponse>('/api/places/walk',input,signal);

// These three endpoints only read/change local, expiring identity state.
export const nearbyIdentityStatus=(input:import('./types').NearbyIdentityStatusRequest,signal:AbortSignal)=>
  request<import('./types').NearbyIdentityResponse>('/api/places/identity/status',input,signal);
export const confirmNearbyIdentity=(input:import('./types').NearbyIdentityConfirmRequest,signal:AbortSignal)=>
  request<import('./types').NearbyIdentityResponse>('/api/places/identity/confirm',input,signal);
export const revokeNearbyIdentity=(input:import('./types').NearbyIdentityRevokeRequest,signal:AbortSignal)=>
  request<import('./types').NearbyIdentityResponse>('/api/places/identity/revoke',input,signal);

// Developer-mode settings: mounted in every live build. The tool endpoints
// answer 404 while the app is in user mode, so the mode switcher itself has to
// work in both modes.
export type DevSettings = {open_mode:string;developer:boolean;unlocked:boolean;modes:string[]};
export const devSettings = () => request<DevSettings>('/api/dev/settings');
export const setOpenMode = (open_mode:string) => request<{open_mode:string;developer:boolean}>('/api/dev/settings',{open_mode});
export const devHealth = () => request<{status:string;mode:string;unlocked:boolean;capabilities:Record<string,boolean>}>('/api/dev/health');
export type DevWorkflowNode = {id:string;label:string;kind:string;description:string};
export type DevWorkflowEdge = {source:string;target:string;label:string;kind:string};
export type DevWorkflow = {version:string;entry:string;terminal:string;nodes:DevWorkflowNode[];edges:DevWorkflowEdge[];engine:{name:string;version:string;compiled:boolean;node_count:number;edge_count:number;mermaid:string};problems?:string[]};
export type DevTraceRun = {run_id:string;label?:string;status?:string;started_at?:number;place_type?:string;event_count?:number;nodes?:string[];finished_at?:string;events?:unknown[];spans?:unknown[];summary?:unknown};
export type DevMetric = {node:string;calls:number;ok:number;errors:number;degraded:number;avg_ms:number};
export type DevMetrics = {version:string;workflow_version:string;source:string;cases:number;policy?:Record<string,Record<string,unknown>>;resilience?:DevResilience;node_metrics:DevMetric[];end_to_end:Record<string,number|boolean>;details?:unknown[]};
export type DevPolicy = {default:Record<string,Record<string,unknown>>;effective:Record<string,Record<string,unknown>>;source:'default'|'file';editable:boolean};
export type DevPolicyPatch = Partial<Record<'retry'|'idempotency'|'degradation', Record<string, number|boolean>>>;
export type DevResilience = {policy:Record<string,Record<string,unknown>>;transient:{ok:boolean;attempts:number;retries:number;compensations:number};hard_failure:{ok:boolean;retries:number;compensations:string[]}};
export const devWorkflow = () => request<DevWorkflow>('/api/dev/workflow');
export const devTraces = () => request<{runs:DevTraceRun[]}>('/api/dev/traces');
export const devTrace = (runId:string) => request<DevTraceRun>('/api/dev/traces/'+encodeURIComponent(runId));
export const devMetrics = () => request<DevMetrics>('/api/dev/metrics');
export const devPolicy = () => request<DevPolicy>('/api/dev/policy');
export const saveDevPolicy = (patch: DevPolicyPatch) => request<DevPolicy>('/api/dev/policy', patch, undefined, 'PUT');
export const resetDevPolicy = () => request<DevPolicy>('/api/dev/policy/reset', {});

// Developer-mode evaluation reports (EV4). Read-only, verified reports under the
// server-managed reports root; export is a plain download of the sanitised report.
export type DevEvalHeadline = Record<string, number | string>;
export type DevEvalReportSummary = {
  id: string; valid: boolean; reason?: string; report_version?: string; kind?: string;
  dataset_version?: string; split?: string | null; mode?: string; interpreter_id?: string;
  reference_date?: string; generated_at?: string; n_samples?: number; n_failures?: number;
  real_calls?: number; fake_calls?: number; headline?: DevEvalHeadline; n_a?: Record<string, string>;
};
export type DevEvalReports = { reports: DevEvalReportSummary[]; count: number; root: string; real_calls_allowed: boolean };
export type DevEvalSample = { case_id?: string; status?: string; error?: string | null; expected?: unknown; predicted?: unknown; meta?: Record<string, unknown>; na?: Record<string, unknown> };
export type DevEvalReport = {
  report_version: string; generated_at?: string; config: Record<string, unknown>;
  dataset_summary: Record<string, unknown>; metrics: Record<string, unknown>;
  sample_results: DevEvalSample[]; errors?: unknown[]; limitations?: string[];
  real_calls?: number; fake_calls?: number; sanitised?: boolean;
};
export type DevEvalCompare = {
  comparable: boolean; reason?: string; variant_a?: unknown; variant_b?: unknown;
  metric_deltas?: Record<string, unknown>; changed_samples?: unknown[]; n_changed?: number;
};
export const devEvaluations = () => request<DevEvalReports>('/api/dev/evaluations');
export const devEvaluation = (id: string) => request<DevEvalReport>('/api/dev/evaluations/' + encodeURIComponent(id));
export const devEvaluationCompare = (a: string, b: string) =>
  request<DevEvalCompare>('/api/dev/evaluations/compare?a=' + encodeURIComponent(a) + '&b=' + encodeURIComponent(b));
export const devEvaluationExportUrl = (id: string, format: 'json' | 'csv') =>
  '/api/dev/evaluations/' + encodeURIComponent(id) + '/export?format=' + format;
