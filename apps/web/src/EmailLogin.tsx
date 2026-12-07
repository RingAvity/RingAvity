import {useEffect,useRef,useState,type FormEvent,type ReactNode} from 'react';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {api,post} from './api';
import {useText} from './i18n';
import {Button,Failure} from './WorkbenchUI';
import './EmailLogin.css';

type Widget={render:(element:HTMLElement,options:Record<string,unknown>)=>string;remove:(id:string)=>void;reset:(id:string)=>void};
const globalWidget=()=>(window as Window&{turnstile?:Widget}).turnstile;
const scriptUrl='https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
let pending:Promise<Widget>|undefined;

function loadWidget(){
 if(globalWidget())return Promise.resolve(globalWidget()!);
 if(pending)return pending;
 pending=new Promise<Widget>((resolve,reject)=>{
  const tag=document.createElement('script');tag.src=scriptUrl;tag.async=true;tag.defer=true;
  const timer=window.setTimeout(fail,12000);
  function fail(){clearTimeout(timer);tag.remove();pending=undefined;reject(new Error('Turnstile unavailable'));}
  tag.addEventListener('error',fail,{once:true});
  tag.addEventListener('load',()=>{
   const widget=globalWidget();if(!widget){fail();return;}
   clearTimeout(timer);resolve(widget);
  },{once:true});
  document.head.appendChild(tag);
 });
 return pending;
}

function emailLanguage(){
 return (navigator.languages||[navigator.language]).map(v=>v.toLowerCase().split('-')[0]).find(v=>v==='zh'||v==='en')||'en';
}

export default function EmailLogin({qr,onSuccess}:{qr:ReactNode;onSuccess:()=>Promise<unknown>|void}){
 const t=useText(),qc=useQueryClient();
 const config=useQuery({queryKey:['email-auth-config'],queryFn:()=>api<{enabled:boolean;sitekey:string}>('/auth/email/config'),retry:false,staleTime:60000});
 const [mode,setMode]=useState<'qr'|'address'|'code'>('qr'),[address,setAddress]=useState(''),[code,setCode]=useState(''),[token,setToken]=useState('');
 const [sending,setSending]=useState(false),[error,setError]=useState<unknown>(),[widgetError,setWidgetError]=useState(false),[cycle,setCycle]=useState(0);
 const [retryAt,setRetryAt]=useState(0),[expiresAt,setExpiresAt]=useState(0),[clock,setClock]=useState(Date.now());
 const mount=useRef<HTMLDivElement>(null),widgetId=useRef<string|undefined>(undefined),running=useRef(false);
 const emailField=useRef<HTMLInputElement>(null),codeField=useRef<HTMLInputElement>(null);
 const sitekey=config.data?.sitekey;
 const cooldown=Math.max(0,Math.ceil((retryAt-clock)/1000));
 const expired=mode==='code'&&expiresAt>0&&clock>=expiresAt;
 const zhUI=t('zh','en')==='zh';

 useEffect(()=>{
  if(mode!=='code'&&mode!=='address')return;
  const timer=window.setInterval(()=>setClock(Date.now()),1000);
  return ()=>clearInterval(timer);
 },[mode]);
 useEffect(()=>{
  if(mode==='address')emailField.current?.focus();
  if(mode==='code')codeField.current?.focus();
 },[mode]);
 useEffect(()=>{
  if(mode!=='address'||!sitekey||!mount.current)return;
  let active=true,widget:Widget|undefined,id:string|undefined;
  setToken('');setWidgetError(false);
  void loadWidget().then(instance=>{
   const node=mount.current;if(!active||!node)return;
   widget=instance;
   id=instance.render(node,{sitekey,action:'ringavity_email_login',size:node.clientWidth<300?'compact':'normal',
    theme:document.documentElement.dataset.theme==='dark'?'dark':'light',language:zhUI?'zh-CN':'en',
    callback:(value:string)=>{if(active){setToken(value);setWidgetError(false);}},
    'expired-callback':()=>{if(active)setToken('');},
    'error-callback':()=>{if(active){setToken('');setWidgetError(true);}return true;},
    'timeout-callback':()=>{if(active){setToken('');setWidgetError(true);}},
   });widgetId.current=id;
  }).catch(()=>{if(active)setWidgetError(true);});
  return ()=>{active=false;if(widget&&id!==undefined)widget.remove(id);widgetId.current=undefined;};
 },[mode,sitekey,cycle,zhUI]);

 async function send(event:FormEvent){
  event.preventDefault();if(!token||running.current)return;
  running.current=true;setSending(true);setError(undefined);
  try{
   const result=await post<{expires_in:number;resend_after:number}>('/auth/email/request',{email:address.trim(),turnstile_token:token,language:emailLanguage()});
   const stamp=Date.now();setClock(stamp);setRetryAt(stamp+result.resend_after*1000);setExpiresAt(stamp+result.expires_in*1000);
   setCode('');setToken('');setMode('code');
  }catch(e){setError(e);setToken('');if(widgetId.current!==undefined)globalWidget()?.reset(widgetId.current);}
  finally{running.current=false;setSending(false);}
 }
 async function verify(event:FormEvent){
  event.preventDefault();if(running.current||expired||!/^\d{6}$/.test(code))return;
  running.current=true;setSending(true);setError(undefined);
  try{await post('/auth/email/verify',{code});await onSuccess();}
  catch(e){setError(e);codeField.current?.select();}
  finally{running.current=false;setSending(false);}
 }
 function showQR(){setError(undefined);setToken('');void qc.invalidateQueries({queryKey:['auth-qr']});qc.removeQueries({queryKey:['auth-status']});setMode('qr');}

 if(mode==='qr')return <>{qr}{config.data?.enabled&&<div className="email-login-entry"><Button onClick={()=>{setError(undefined);setMode('address');}}>{t('邮箱登录','Sign in with email')}</Button></div>}</>;
 return <section className="email-login" aria-label={t('邮箱登录','Email sign-in')}>
  <h2>{mode==='code'?t('输入验证码','Enter the code'):t('邮箱登录','Sign in with email')}</h2>
  <Failure error={error}/>
  {mode==='address'?<form onSubmit={send}>
   <label>{t('邮箱地址','Email address')}<input ref={emailField} type="email" inputMode="email" autoComplete="email" spellCheck={false} required maxLength={254} value={address} onChange={e=>setAddress(e.target.value)}/></label>
   <div ref={mount} className="email-turnstile" aria-label={t('人机验证','Human verification')}/>
   {widgetError&&<div role="alert" className="email-login-error"><p>{t('人机验证暂不可用。','Human verification is unavailable.')}</p><Button icon="reset" onClick={()=>setCycle(v=>v+1)}>{t('重试验证','Retry verification')}</Button></div>}
   <Button primary type="submit" disabled={!token||sending} icon={sending?'loading':undefined}>{t('发送验证码','Send code')}</Button>
  </form>:<form onSubmit={verify}>
   <p className="email-login-address">{t('验证码已发送至','Code sent to')} <strong>{address.trim()}</strong></p>
   <label>{t('6 位验证码','6-digit code')}<input ref={codeField} type="text" className="email-login-code" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" required maxLength={6} value={code} onChange={e=>setCode(e.target.value.replace(/\D/g,'').slice(0,6))}/></label>
   {expired&&<p role="status">{t('验证码已过期。','The code has expired.')}</p>}
   <Button primary type="submit" disabled={sending||expired||code.length!==6} icon={sending?'loading':undefined}>{t('登录','Sign in')}</Button>
   <div className="email-login-actions"><Button disabled={sending} onClick={()=>{setError(undefined);setMode('address');}}>{t('更换邮箱','Use another email')}</Button><Button disabled={!!cooldown||sending} onClick={()=>{setError(undefined);setMode('address');}}>{cooldown?t(`${cooldown} 秒后可重发`,`Resend in ${cooldown}s`):t('重新获取验证码','Request a new code')}</Button></div>
  </form>}
  <div className="email-login-entry"><Button disabled={sending} icon="back" onClick={showQR}>{t('其他登录方式','Alternative sign-in')}</Button></div>
 </section>;
}
