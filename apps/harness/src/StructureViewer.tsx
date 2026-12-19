import Portable3D,{hasGL} from './studio/Portable3D'
import {useEffect,useRef,useState} from 'react';
import {AppIcon} from './AppIcon';
import {useText} from './i18n';
import type {Structure,SelectedResidue} from './api';
import 'molstar/build/viewer/molstar.css';
type Props={pickIndex?:(i:number)=>void;marked?:number;coordinates?:string;structure:Structure;chain?:string;residue?:number;onResidueSelect?:(selection:SelectedResidue)=>void;camera?:unknown;onCameraChange?:(camera:unknown)=>void};
export default function StructureViewer(p:Props){const [gl]=useState(hasGL);return gl?<MolViewer {...p}/>:<Portable3D pick={p.pickIndex} marked={p.marked} raw={p.coordinates} url={'/api/v1/files/'+p.structure.file_id+'/content'}/>}
function MolViewer({structure,coordinates,pickIndex,marked,chain,residue,onResidueSelect,camera,onCameraChange}:Props){
 const target=useRef<HTMLDivElement>(null),viewer=useRef<any>(null),callbacks=useRef({onResidueSelect,onCameraChange}),applyingCamera=useRef(false),surfaceRef=useRef<any>(null),lastSelection=useRef<string|undefined>(undefined);
 const [error,setError]=useState(false),[loading,setLoading]=useState(true),[surface,setSurface]=useState(false),[hasConfidence,setHasConfidence]=useState(false),[confidence,setConfidence]=useState(false);const [portable,fallback]=useState(false);const t=useText();callbacks.current={onResidueSelect,onCameraChange};
 useEffect(()=>{let ended=false;const subscriptions:{unsubscribe:()=>void}[]=[];setLoading(true);setError(false);setSurface(false);setHasConfidence(false);setConfidence(false);surfaceRef.current=null;
  (async()=>{const [{Viewer},{StructureElement,StructureProperties}]=await Promise.all([import('molstar/lib/apps/viewer/app'),import('molstar/lib/mol-model/structure')]);
   if(ended||!target.current)return;
   const v=await Viewer.create(target.current,{layoutIsExpanded:false,layoutShowControls:false,layoutShowRemoteState:false,layoutShowSequence:false,layoutShowLog:false,layoutShowLeftPanel:false,viewportShowControls:false,viewportShowReset:false,viewportShowExpand:false,viewportShowToggleFullscreen:false,viewportShowSettings:false,viewportShowSelectionMode:false,viewportShowAnimation:false,viewportShowTrajectoryControls:false,volumeStreamingDisabled:true,extensions:[],viewportBackgroundColor:document.documentElement.dataset.theme==='dark'?'#232225':'#f7f7f6',pixelScale:1});
   if(ended){v.dispose();return;}
 if(!v.plugin.canvas3d || !target.current?.querySelector('canvas')){v.dispose();fallback(true);return;}viewer.current=v;
   if(coordinates)await v.loadStructureFromData(coordinates,structure.format==='pdb'?'pdb':'mmcif');
   else await v.loadStructureFromUrl('/api/v1/files/'+structure.file_id+'/content',structure.format==='pdb'?'pdb':'mmcif',false);
   // Only prediction files may use their pLDDT field; experimental B-factors
   // are not confidence values. Mol* checks actual quality-assessment data.
   if(['boltz','alphafold_db'].includes(structure.provider)){
    const {PLDDTConfidenceColorThemeProvider:quality}=await import('molstar/lib/extensions/model-archive/quality-assessment/color/plddt');
    const registry=v.plugin.representation.structure.themes.colorThemeRegistry;
    if(!registry.has(quality))registry.add(quality);
    const entries=v.plugin.managers.structure.hierarchy.current.structures;
    const applicable=entries.some((entry:any)=>quality.isApplicable({structure:entry.cell.obj?.data}));
    if(applicable){for(const entry of entries)await v.plugin.managers.structure.component.updateRepresentationsTheme(entry.components,{color:'plddt-confidence' as any});if(!ended){setHasConfidence(true);setConfidence(true);}}
   }
   subscriptions.push(v.plugin.behaviors.interaction.click.subscribe((event:any)=>{const loci=event.current?.loci;if(!StructureElement.Loci.is(loci))return;const location=StructureElement.Loci.getFirstLocation(loci);if(!location)return;
    const chainId=StructureProperties.chain.auth_asym_id(location),number=StructureProperties.residue.auth_seq_id(location),insertion=StructureProperties.residue.pdbx_PDB_ins_code(location).trim();
    const mapping=structure.residue_mapping?.[chainId]?.find(item=>item.auth_seq_id===number&&(item.insertion_code||'').replace(/[.?]/g,'')===insertion.replace(/[.?]/g,''));
    if(mapping)callbacks.current.onResidueSelect?.({chain:chainId,position:mapping.position_uniprot});
   }));
   if(v.plugin.canvas3d)subscriptions.push(v.plugin.canvas3d.camera.stateChanged.subscribe((snapshot:any)=>{if(!applyingCamera.current)callbacks.current.onCameraChange?.(snapshot);}));
   if(!ended)setLoading(false);
  })().catch(()=>{if(!ended){setError(true);setLoading(false);}});
  return()=>{ended=true;subscriptions.forEach(value=>value.unsubscribe());viewer.current?.dispose();viewer.current=null;};
 },[structure.file_id,coordinates]);
 // A sequence index is translated only through the server's author-residue map.
 useEffect(()=>{if(!viewer.current||!residue||!chain||loading)return;const mapped=structure.residue_mapping?.[chain]?.find(item=>item.position_uniprot===residue);if(!mapped)return;
  // Open each coordinate file as an overview. Only an explicit subsequent site
  // change zooms into a residue; a restored/default site must not hide the fold.
  const key=structure.file_id+':'+chain+':'+residue;if(lastSelection.current===key)return;
  const focus=lastSelection.current?.startsWith(structure.file_id+':');lastSelection.current=key;
  viewer.current.structureInteractivity({elements:{items:[{auth_asym_id:mapped.chain_id,auth_seq_id:mapped.auth_seq_id,...(mapped.insertion_code&&!['.','?'].includes(mapped.insertion_code)?{pdbx_PDB_ins_code:mapped.insertion_code}:{})}]},action:focus?['focus','select']:['select']});
 },[chain,residue,loading,structure.residue_mapping]);
 useEffect(()=>{if(!camera||!viewer.current?.plugin.canvas3d||loading)return;applyingCamera.current=true;viewer.current.plugin.canvas3d.camera.setState(camera,0);applyingCamera.current=false;},[camera,loading]);
 async function toggleSurface(){const plugin=viewer.current?.plugin;if(!plugin||loading)return;try{if(surfaceRef.current){await plugin.state.data.build().delete(surfaceRef.current.ref).commit();surfaceRef.current=null;setSurface(false);}else{const selected=plugin.managers.structure.hierarchy.current.structures[0];if(!selected)return;surfaceRef.current=await plugin.builders.structure.representation.addRepresentation(selected.cell,{type:'molecular-surface',typeParams:{alpha:.18},color:'chain-id'});setSurface(true);}}catch{setError(true);}}
 async function toggleConfidence(){const plugin=viewer.current?.plugin;if(!plugin||loading||!hasConfidence)return;try{for(const entry of plugin.managers.structure.hierarchy.current.structures)await plugin.managers.structure.component.updateRepresentationsTheme(entry.components,{color:confidence?'chain-id':'plddt-confidence'});setConfidence(value=>!value);}catch{setError(true);}}
 if(portable)return <Portable3D pick={pickIndex} marked={marked} raw={coordinates} url={'/api/v1/files/'+structure.file_id+'/content'}/>;
 return <div className="protein-viewer"><div className="protein-heading"><span>{structure.provider==='boltz'?t('结构预测','Predicted structure'):structure.provider.replaceAll('_',' ')}</span><strong>{structure.accession}</strong></div><div ref={target} className="molstar-canvas"/>{loading&&<div className="viewer-message"><AppIcon name="loading"/>{t('载入结构坐标','Loading atomic coordinates')}</div>}{error&&<div className="viewer-message">{t('结构未载入，请重新打开','Structure loading failed. Open again.')}</div>}{confidence&&<div className="confidence-legend"><span>pLDDT</span><i aria-hidden="true"/><span>0–100</span></div>}<div className="viewer-bottom"><span>{t('点击残基 · 拖动旋转','Select residue · Drag to rotate')}</span><div className="icon-tools">{hasConfidence&&<button className={confidence?'selected':''} onClick={toggleConfidence} title={t('置信度着色','Confidence coloring')} aria-label={t('切换置信度着色','Toggle confidence coloring')} aria-pressed={confidence} disabled={loading}><AppIcon name="filter"/></button>}<button className={surface?'selected':''} onClick={toggleSurface} aria-label={t('切换分子表面','Toggle molecular surface')} disabled={loading}><AppIcon name="protein"/></button><button onClick={()=>viewer.current?.plugin.managers.camera.reset()} aria-label={t('居中结构','Reset structure view')}><AppIcon name="fit"/></button></div></div></div>;
}
