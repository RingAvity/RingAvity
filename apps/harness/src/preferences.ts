/** Embedded and privacy-mode browsers may deny storage without denying the site. */
export function readPreference(key:string,fallback=''){
 try{return localStorage.getItem(key)||fallback;}catch{return fallback;}
}
export function writePreference(key:string,value:string){
 try{localStorage.setItem(key,value);}catch{/* Preferences are optional; navigation is not. */}
}
