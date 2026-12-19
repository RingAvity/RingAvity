import {readPreference} from './preferences';
export type Compound = { id: string; name: string; formula?: string; smiles?: string; inchi_key?: string; molecular_weight?: number; source_url?: string };
/** Source databases sometimes embed typography in names. Render plain React text. */
export function scientificLabel(value:string|undefined){
 const entities:Record<string,string>={amp:'&',lt:'<',gt:'>',quot:'"',apos:"'",nbsp:' '};
 return (value||'').replace(/\s*·\s*$/,'').trim().replace(/&(#x[0-9a-f]+|#\d+|amp|lt|gt|quot|apos|nbsp);/gi,(_match,key:string)=>{
  if(key[0]!=='#')return entities[key.toLowerCase()]||_match;
  const code=parseInt(key[1].toLowerCase()==='x'?key.slice(2):key.slice(1),key[1].toLowerCase()==='x'?16:10);
  return code>0&&code<=0x10ffff?String.fromCodePoint(code):_match;
 }).replace(/<\/?(?:i|em|b|strong|sub|sup)(?:\s[^>]*)?>/gi,'');
}
export type Step = { reaction_id: string; equation: string; ec: string | string[]; substrates: Compound[]; products: Compound[]; cofactors?: string[]; source_url?: string };
export type Route = { id: string; title: string; source: string; source_url?: string; species?: string; steps: Step[] };
export type Study = { id: string; title: string; target_compound_id: string; compound?: Compound; target?: Compound; created_at?: string; updated_at?: string; status?: string };
export type Enzyme = { id: string; name: string; organism: string; sequence: string; accession: string; source_url?: string };
export type ResidueMapping={position_uniprot:number;auth_seq_id:number;label_seq_id?:number;insertion_code?:string;chain_id:string};
export type Structure = { id: string; provider: string; accession: string; use_scope: string; file_id?: string; enzyme_id?:string;variant_id?:string; components?:string[]; chains?: (string | {id:string; sequence?:string})[]; sequence?: string; format?: string; source_url?: string;residue_mapping?:Record<string,ResidueMapping[]> };
export type Evidence = { id:string; title:string; year?:string; abstract?:string; source_url?:string; authors?:string };
export type JobProgress = { stage?:string; stage_label?:string; percent?:number|null; step_current?:number|null; step_total?:number|null; detail?:string; metrics?:Record<string,any>; updated_at?:string; history?:{stage:string;stage_label?:string;at?:string}[] };
export type Job = { id:string; study_id:string; status:string; phase?:string; created_at?:string; elapsed_seconds?:number; queue_position?:number; error_code?:string; progress?:JobProgress|null; events?:{phase:string;message:string}[] };
export type Mutation={position:number;wt:string;mutant:string;chain:string};
export type Variant={id:string;enzyme_id:string;sequence:string;mutations:Mutation[];status?:string;name?:string;structure_id?:string};
export type SelectedResidue={position:number;chain:string};
export type ContextRevision={revision:number;created_at?:string;reason?:string;context?:Partial<ResearchContext>};
export type ResearchContext={study_id:string;revision:number;target_compound:Compound;plant_organism:string;selected_route_id:string|null;terminal_reaction_id:string|null;substrate_ids:string[];enzyme_id:string|null;protein_sequence:{sequence:string;accession:string;sha256:string}|null;structure_id:string|null;variant_ids:string[];docking_job_ids:string[];evidence_ids:string[];selected_residues:SelectedResidue[];docking_config:Record<string,unknown>;invalidated:string[];enzyme:Enzyme|null;structure:Structure|null;variants:Variant[];jobs:Job[];history:ContextRevision[];docking_plans?:DockingPlan[];lineage?:{ligand?:Compound;provenance?:Record<string,unknown>;enzyme_id:string}};
export type DesignCandidate={id:string;name:string;position_uniprot:number;wt_aa:string;mutant_aa:string;chain_id:string;structure_residue_id?:ResidueMapping;site_type:string;goal:string;rationale:string;evidence_ids:string[];expected_observation:string;status:string};
export type DockingPlan={id:string;study_id?:string;status?:string;configuration?:Record<string,unknown>;receptor_ids?:string[];ligand_id?:string;protocol?:Record<string,unknown>;sha256?:string;context_revision?:number;job_id?:string;requires_confirmation?:boolean;summary?:unknown};
export class APIError extends Error { code:string; constructor(code:string,message:string){super(message);this.code=code;window.dispatchEvent(new CustomEvent('ringavity:public-error',{detail:{code}}));} }
let csrf='';
export function setCSRF(token:string){csrf=token;}
export async function api<T>(path:string,options:RequestInit={}):Promise<T>{
 const language=readPreference('ringavity.language','zh');
 const headers:Record<string,string>={'Accept-Language':language,...options.headers as Record<string,string>};
 if(csrf&&options.method&&options.method!=='GET')headers['X-CSRF-Token']=csrf;
 if(options.body && !(options.body instanceof FormData))headers['Content-Type']='application/json';
 const controller=new AbortController();
 const cancel=()=>controller.abort();
 if(options.signal?.aborted)cancel();else options.signal?.addEventListener('abort',cancel,{once:true});
 const timeout=setTimeout(cancel,90000);
 try{
  const response=await fetch('/api/v1'+path,{credentials:'same-origin',...options,headers,signal:controller.signal});
  const json=await response.json().catch(()=>null);
  if(!response.ok){
   if(response.status===401&&!path.startsWith('/auth/'))window.dispatchEvent(new Event('ringavity:auth-expired'));
   throw new APIError(json?.code||'request_failed',json?.message||(language==='en'?'Request failed':'请求未完成')+` (HTTP ${response.status})`);
  }
  if(!json||!Object.prototype.hasOwnProperty.call(json,'data'))throw new APIError('RESPONSE_INVALID',language==='en'?'Response format was not recognized. Try again.':'返回内容格式异常，请重新载入');
  return json.data as T;
 }catch(error){
  if(error instanceof APIError)throw error;
  if(options.signal?.aborted)throw error;
  throw new APIError(controller.signal.aborted?'REQUEST_TIMEOUT':'NETWORK_ERROR',language==='en'?(controller.signal.aborted?'The request timed out. Try again.':'Connection interrupted. Reconnect and try again.'):(controller.signal.aborted?'请求超时，请重试':'连接中断，请恢复网络后重试'));
 }finally{clearTimeout(timeout);options.signal?.removeEventListener('abort',cancel);}
}
export const post=<T,>(path:string,value:unknown,headers:Record<string,string>={})=>api<T>(path,{method:'POST',body:JSON.stringify(value),headers});

/** Parse our backend's SSE envelopes; OpenAI credentials never reach the browser. */
export async function streamPost(path:string,value:unknown,onEvent:(event:string,data:any)=>void,signal:AbortSignal,extra:Record<string,string>={}){
 const response=await fetch('/api/v1'+path,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','Accept-Language':readPreference('ringavity.language','zh'),'X-CSRF-Token':csrf,Accept:'text/event-stream',...extra},body:JSON.stringify(value),signal});
 if(response.status===401)window.dispatchEvent(new Event('ringavity:auth-expired'));
 if(!response.ok){const error=await response.json().catch(()=>({}));throw new APIError(error.code||'request_failed',error.message||'HTTP '+response.status);}
 if(response.headers.get('content-type')?.includes('application/json')){
  const out=(await response.json()).data
  onEvent('text_delta',{delta:out.answer})
  onEvent('done',out)
  return
 }
 if(!response.body)throw new Error('Response stream unavailable');
 const reader=response.body.getReader(),decoder=new TextDecoder();let buffer='';
 try{while(true){const {value,done}=await reader.read();buffer=(buffer+decoder.decode(value,{stream:!done})).replace(/\r\n/g,'\n');let boundary;
  while((boundary=buffer.indexOf('\n\n'))>=0){const block=buffer.slice(0,boundary);buffer=buffer.slice(boundary+2);let event='message';const lines:string[]=[];for(const line of block.split('\n')){if(line.startsWith('event:'))event=line.slice(6).trim();if(line.startsWith('data:'))lines.push(line.slice(5).trimStart());}if(lines.length)onEvent(event,JSON.parse(lines.join('\n')));}
  if(done)break;
 }}finally{reader.releaseLock();}
}
