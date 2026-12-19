import React from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { isManual } from './routes'
if(!window.harness && isManual(location.pathname)){
 const url=new URL(location.href)
 const study=url.pathname.match(/^\/research\/([\w-]+)(?:\/([\w-]+))?\/?$/)
 const [,kind,run]=url.pathname.split('/')
 const stage=study?.[2]||kind
 const target:Record<string,string>={catalog:'search',pathways:'pathways',enzyme:'protein',design:'plan',docking:'docking',runs:'docking',records:'docking',research:'search'}
 url.pathname=study?'/workspace/chat/'+study[1]:'/workspace'
 if(target[stage]){url.searchParams.set('view','research');url.searchParams.set('tab',target[stage])}
 if(kind==='runs'&&run)url.searchParams.set('run',run)
 history.replaceState({},'',url)
}
const App = React.lazy(()=>import('./studio/Studio'))
const client = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false, staleTime: 30000 } },
})
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={client}>
    <React.Suspense fallback={null}>
      <App />
    </React.Suspense>
  </QueryClientProvider>,
)
