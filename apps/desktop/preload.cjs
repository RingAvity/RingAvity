const { contextBridge, ipcRenderer: ipc } = require('electron')
const listen = (ev, cb) => {
  const handler = (_, ...args) => cb(...args)
  ipc.on(ev, handler)
  return () => ipc.removeListener(ev, handler)
}
contextBridge.exposeInMainWorld('harness', {
  readOffice:(name,bytes)=>ipc.invoke('office:read',name,bytes),
  writeOffice:(kind,text,title)=>ipc.invoke('office:write',kind,text,title),
  tool:(name,args)=>ipc.invoke('agent:tool',name,args),
  reference:(kind,q,expand=false)=>ipc.invoke('reference:read',kind,q,expand),
  lookup: (kind,q) => ipc.invoke('catalog:public', kind,q),
  list: () => ipc.invoke('project:list'),
  read: (id) => ipc.invoke('project:read', id),
  save: (d) => ipc.invoke('project:save', d),
  profile: () => ipc.invoke('model:profile'),
  configure: (profile) => ipc.invoke('model:configure', profile),
  chat: async (messages, delta) => {
    const clean = listen('model:delta', delta)
    try {
      await ipc.invoke('model:chat', messages)
    } finally {
      clean()
    }
  },
  stop: () => ipc.send('model:stop'),
  preview: (i, view) => ipc.invoke('view:open', i, view),
  cite: (i, view) => ipc.send('view:cite', i, view),
  onCite: (cb) => listen('view:selection', cb),
})
