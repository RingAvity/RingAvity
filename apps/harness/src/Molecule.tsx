import {useEffect,useState} from 'react';
import wasmUrl from '@rdkit/rdkit/RDKit_minimal.wasm?url';
let runtime:Promise<any>|undefined;
function rdkit(){return runtime??=import('@rdkit/rdkit').then(m=>m.default({locateFile:()=>wasmUrl}));}
/** The SVG is generated locally from the actual returned SMILES, never a placeholder molecule. */
export default function Molecule({smiles,label}:{smiles?:string;label?:string}){
 const [svg,setSvg]=useState('');
 useEffect(()=>{let alive=true;if(!smiles){setSvg('');return;}rdkit().then(r=>{const mol=r.get_mol(smiles);if(mol){const raw=mol.get_svg_with_highlights(JSON.stringify({width:270,height:145,backgroundColour:[1,1,1,0],bondLineWidth:1.6}));mol.delete();if(alive)setSvg(raw);}}).catch(()=>{if(alive)setSvg('');});return()=>{alive=false;};},[smiles]);
 return <div className="molecule" role="img" aria-label={label||smiles||''}>{svg?<span dangerouslySetInnerHTML={{__html:svg}}/>:<code>{smiles||'—'}</code>}</div>;
}
