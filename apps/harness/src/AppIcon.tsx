import {MorphIcon} from 'morphicons/react';
import {Search,ArrowRight,ArrowLeft,Network,Dna,FlaskConical,FolderOpen,BookOpen,Sun,Moon,Languages,LogOut,Command,Plus,Minus,Maximize,Download,Upload,Check,X,LoaderCircle,ChevronRight,RotateCcw,PanelRightClose,Menu,Move,ExternalLink,Filter} from 'lucide';
const icons={search:Search,next:ArrowRight,back:ArrowLeft,path:Network,protein:Dna,dock:FlaskConical,records:FolderOpen,evidence:BookOpen,sun:Sun,moon:Moon,language:Languages,logout:LogOut,command:Command,plus:Plus,minus:Minus,fit:Maximize,download:Download,upload:Upload,check:Check,close:X,loading:LoaderCircle,chevron:ChevronRight,reset:RotateCcw,collapse:PanelRightClose,menu:Menu,move:Move,external:ExternalLink,filter:Filter};
export type IconName=keyof typeof icons;
/** Every UI pictogram is rendered through the same Morphicons entry point. */
export function AppIcon({name,size=18,label}:{name:IconName;size?:number;label?:string}){return <MorphIcon icon={icons[name]} size={size} strokeWidth={1.65} label={label} reducedMotion="user"/>;}
