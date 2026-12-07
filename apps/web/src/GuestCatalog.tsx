import {useState,type ReactNode} from 'react';
import {useQuery} from '@tanstack/react-query';
import {api,scientificLabel,type Compound} from './api';
import {AppIcon} from './AppIcon';
import {useText} from './i18n';
import {Button,Failure,Loading,Source} from './WorkbenchUI';
import './GuestCatalog.css';

const intentKey='ringavity.public.compute-target';
export function readGuestTarget(){return sessionStorage.getItem(intentKey)||'';}
export function clearGuestTarget(){sessionStorage.removeItem(intentKey);}
type Route={id:string;title:string;source:string;species?:string;source_url?:string};

function secureUrl(value?:string){if(!value)return undefined;try{return new URL(value).protocol==='https:'?value:undefined;}catch{return undefined;}}

export default function GuestCatalog({controls,planB,onLogin}:{controls:ReactNode;planB:boolean;onLogin:()=>void}){
 const t=useText(),[value,setValue]=useState(''),[query,setQuery]=useState(''),[selected,setSelected]=useState<Compound>();
 const matches=useQuery({queryKey:['public-chemical-index',query],enabled:query.length>=2,retry:false,staleTime:180000,
  queryFn:({signal})=>api<Compound[]>('/public/compounds?q='+encodeURIComponent(query),{signal})});
 const pathways=useQuery({queryKey:['public-pathway-index',selected?.id],enabled:!!selected,retry:false,staleTime:180000,
  queryFn:({signal})=>api<{routes:Route[]}>('/public/pathways?compound_id='+encodeURIComponent(selected!.id),{signal})});
 function search(term:string){setValue(term);setQuery(term.trim());setSelected(undefined);}
 return <div className="guest-shell"><header className="auth-header"><a className="brand" href="/">Ringavity<span>{planB?t('跨植物路径研究','Cross-plant pathway research'):t('植物芳香族合成研究','Plant aromatic biosynthesis')}</span></a><div className="top-tools">{controls}<Button onClick={()=>{clearGuestTarget();onLogin();}}>{t('登录','Sign in')}</Button></div></header>
  <main className="guest-workbench"><h1>{t('检索化合物','Find a compound')}</h1>
   <form className="target-search" onSubmit={e=>{e.preventDefault();search(value);}}><AppIcon name="search"/><input aria-label={t('化合物名称或标识','Compound name or identifier')} placeholder={t('名称、ChEBI、PubChem 或 KEGG ID','Name, ChEBI, PubChem, or KEGG ID')} value={value} maxLength={150} onChange={e=>setValue(e.target.value)}/><button type="submit" disabled={value.trim().length<2} aria-label={t('检索','Search')}><AppIcon name="next"/></button></form>
   <div className="quick-targets">{[['苯甲醇','Benzyl alcohol'],['水杨酸甲酯','Methyl salicylate'],['异丁香酚','Isoeugenol']].map(([zh,en])=><button key={en} onClick={()=>search(t(zh,en))}>{t(zh,en)}</button>)}</div>
   <Failure error={matches.error||pathways.error}/>
   {matches.isFetching?<Loading/>:matches.data?.length?<section aria-label={t('化合物匹配','Compound matches')} className="guest-results">
    {matches.data.map(c=><div className="guest-row" key={c.id}><div><strong>{scientificLabel(c.name)}</strong><span>{[c.formula,c.id].filter(Boolean).join(' · ')}</span></div><Button icon="next" onClick={()=>setSelected(c)}>{t('查看参考路径','View reference pathways')}</Button></div>)}
   </section>:matches.data&&<p>{t('公开索引没有匹配项。','No match in the public index.')}</p>}
   {selected&&<section className="guest-pathways" aria-label={t('参考路径','Reference pathways')}>
    <div className="guest-subheading"><h2>{scientificLabel(selected.name)} · {t('参考路径','Reference pathways')}</h2><Button primary icon="dock" onClick={()=>{sessionStorage.setItem(intentKey,selected.id);onLogin();}}>{t('继续计算','Continue to computation')}</Button></div>
    {pathways.isFetching?<Loading/>:pathways.data?.routes.length?pathways.data.routes.map(r=><div className="guest-row" key={r.id}><div><strong>{scientificLabel(r.title)}</strong><span>{[r.species,r.source].filter(Boolean).join(' · ')}</span></div><Source href={secureUrl(r.source_url)}>{t('来源','Source')}</Source></div>):pathways.data&&<p>{t('公开索引暂无参考路径。','No reference pathway is in the public index.')}</p>}
   </section>}
  </main><footer className="auth-footer"><a href="mailto:contact@ringavity.org">contact@ringavity.org</a></footer></div>;
}
