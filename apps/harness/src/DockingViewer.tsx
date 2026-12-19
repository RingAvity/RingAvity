import Portable3D,{hasGL} from './studio/Portable3D'
import {useEffect,useRef,useState} from 'react';
import {AppIcon} from './AppIcon';
import {useText} from './i18n';
import 'molstar/build/viewer/molstar.css';
/** Atomic coordinates only: never substitutes a WT structure for a missing pose. */
export default function DockingViewer(p:{receptorId:string;poseId:string}){const [gl]=useState(hasGL);return gl?<MolDock {...p}/>:<Portable3D url={'/api/v1/artifacts/'+p.receptorId+'/content'} pose={'/api/v1/artifacts/'+p.poseId+'/content'}/>}
function MolDock({receptorId,poseId}:{receptorId:string;poseId:string}){
 const target=useRef<HTMLDivElement>(null),view=useRef<any>(null),[state,setState]=useState('loading');const [portable,fallback]=useState(false);const t=useText();
 useEffect(()=>{let ended=false;setState('loading');(async()=>{
  const {Viewer}=await import('molstar/lib/apps/viewer/app');if(ended||!target.current)return;
  const v=await Viewer.create(target.current,{layoutIsExpanded:false,layoutShowControls:false,layoutShowSequence:false,layoutShowLog:false,layoutShowLeftPanel:false,viewportShowControls:false,viewportShowReset:false,viewportShowExpand:false,viewportShowSettings:false,viewportShowSelectionMode:false,viewportShowAnimation:false,viewportShowTrajectoryControls:false,volumeStreamingDisabled:true,extensions:[],viewportBackgroundColor:document.documentElement.dataset.theme==='dark'?'#232225':'#f2eff3'});
  if(ended){v.dispose();return;}
 if(!v.plugin.canvas3d || !target.current?.querySelector('canvas')){v.dispose();fallback(true);return;}view.current=v;
  await v.loadStructureFromUrl('/api/v1/artifacts/'+receptorId+'/content','pdb',false);
  await v.loadStructureFromUrl('/api/v1/artifacts/'+poseId+'/content','sdf',false);
  if(!ended)setState('ready');
 })().catch(()=>{if(!ended)setState('error');});return()=>{ended=true;view.current?.dispose();view.current=null;};},[receptorId,poseId]);
 if(portable)return <Portable3D url={'/api/v1/artifacts/'+receptorId+'/content'} pose={'/api/v1/artifacts/'+poseId+'/content'}/>;
 return <div className="protein-viewer"><div ref={target} className="molstar-canvas"/>{state!=='ready'&&<div className="viewer-message">{state==='loading'?t('载入受体与实际结合姿势','Loading receptor and actual pose'):t('坐标未载入，请重试','Coordinates could not be loaded')}</div>}<div className="viewer-bottom"><span>{t('受体与底物结合姿势','Receptor and substrate pose')}</span><button onClick={()=>view.current?.plugin.managers.camera.reset()} aria-label={t('居中姿势','Reset pose view')}><AppIcon name="fit"/></button></div></div>;
}
